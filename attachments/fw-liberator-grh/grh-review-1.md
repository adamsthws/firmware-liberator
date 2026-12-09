# Review 1: branch esp8266-fault-suite (fw-liberator-grh), tip fabb90608

Scope: `git log main..esp8266-fault-suite` (13 commits). Paths are relative to
the worktree the branch worktree. PY = the checkout's .venv/bin/python.

Counts: 2 bugs, 5 should-fix, 5 nits.

Checked with no finding:
- routes.settle_route's "outdated" guard: every family has SOURCES, and the test fails on regression.
- revive_problem has the same semantics as the Espressif rule it replaces. UNSEEN_OFF is unchanged.
- The Beken prep, batch and status paths match their old behaviour: same logs, same folders, same order.
- Lists do not depend on the hash seed (there is a test).
- `list` gives 724 ids.
- ota_push `served` and helper `as_sent` run only under --simulate-bad-image.
- The diff has no private identifiers. ESP_E38E00 comes from the made-up otp_mac(0) = 12:34:56:e3:8e:00.
- All 13 commits are signed, and none has attribution.

---

## Bugs

### B1. A cut that misses, or a brick outside a window, whose container goes ends as EMULATOR-LOST-AGAIN (DONE), never BRICK or MISTIMED

- **Where:** tools/beken/emulator/fault_suite.py:2547 (the recovery loop of write_cut_scenario), with :1368-1373 (recover -> before_run) and tools/repo/emulator_harness.py:532-542.
- **The problem:** `bricked()` is the only caller of `instance.starts.ended_by_device()`. The loop condition calls it only when `window` is set: `not (watch.fired and window and bricked())`.
  - Take a cut at a part outside a window, or a cut that landed somewhere else, for example in sector 0 through a wrong N or span, or a late KEEP_OFF. If it leaves a flash that bekensim's loader refuses, the ESP8266 container goes away. That is the very case commit 5c7b1cd66 describes.
  - The next `recover()` calls `starts.before_run()`. That sees GONE with `device_ended` unset, sets `outside`, and raises EmulatorLost.
  - run_scenario catches EmulatorLost and gives `lost_verdict`, which skips write_cut_verdict entirely. So the result is not BRICK (NEVER_ACCEPTED) and not MISTIMED. It is EMULATOR-RESTARTED, and on the next batch EMULATOR-LOST-AGAIN, which is in fault_verdicts.DONE.
  - So a missed cut that bricks the device is counted as done after two batches.
  - The unit test `test_another_part_bricked_is_a_brick_after_every_run_a_person_tries` mocks `recover`, so it never reaches before_run.
- **Show:**
  ```
  PY -c "
  from tools.repo import emulator_harness as h
  ids=iter(['c1','c1',h.GONE]); s=h.EmulatorStarts(lambda: next(ids), lambda: '')
  s.seen(); s.seen(polling=True); s.before_run()"      # raises EmulatorLost
  grep -n "not (watch.fired and window and bricked())" tools/beken/emulator/fault_suite.py
  grep -n "^DONE" tools/repo/fault_verdicts.py           # EMULATOR_LOST_AGAIN is DONE
  ```
- **Fix:** In write_cut_scenario, once the cut has fired, look at `bricked()` before each `recover()` whatever the window. A bricked device then breaks out of the loop: window or not, nothing a person does recovers it. write_cut_verdict then returns MISTIMED, EXPECTED-BRICK or BRICK. Alternatively, catch EmulatorLost inside write_cut_scenario after a fired cut and re-check `bricked()`. Add a test whose `recover` is the real one over an EmulatorStarts that sees GONE.

### B2. keep_cut_off and end_if_bricked have no deadline, so RUN_LIMIT never applies to the cut run

- **Where:** tools/beken/emulator/fault_suite.py:2470-2481 (keep_cut_off) and :2490-2500 (end_if_bricked).
- **The problem:** Both loop `while run.poll() is None` with no deadline. `finish()`, the only thing that kills a run at RUN_LIMIT, runs only after they return.
  - If a run stalls in the step (a prompt nobody answers, a device that never answers) and the cut never comes, keep_cut_off spins for ever. The same holds for end_if_bricked once a window cut has fired on a device that is not bricked.
  - The batch worker then hangs with its emulator slot held. Every other wait in the runner (wait_for_step, at_point, in_emulator) is bounded by the suite's RUN_LIMIT.
- **Show** (exits 124, never returns, even with RUN_LIMIT=1):
  ```
  timeout 8 PY -c "
  from types import SimpleNamespace as N; from unittest import mock
  from tools.beken.emulator import fault_suite as f
  f.STEP_POLL=0.01; f.RUN_LIMIT=1
  with mock.patch.object(f,'happened',return_value=False):
      f.keep_cut_off(None,{'step':'L1'},{'keep_off':'x'},N(poll=lambda:None),N(fired=None),{})"; echo $?
  ```
- **Fix:** Give both loops a deadline of `started + suite_of(instance).RUN_LIMIT`, using the run's start time that run_to_step returns. Then fall through to `finish()`, which kills the run. Add a test with a run that never ends.

---

## Should-fix

### S1. The attended ESP8266 engine ignores a failed test-flash build and starts from whatever flash-N.bin was built last

- **Where:** tools/espressif/emulator/esp8266/attended_engine.py:65-75 (fresh), tools/repo/attended_bekensim.py:80-84 (call).
- **The problem:** `fresh()` clears the state, then runs `esp8266-emu.sh flash ...` through `call()`. `call()` is `subprocess.call`, and its exit status is dropped.
  - `flash` writes $EMU/flash-N.bin, which persists across scenarios (esp8266-emu.sh:199). `device` copies that file into the empty state (esp8266-emu.sh:281-283).
  - So when a build fails, for example a fetch of a published file fails, the scenario runs silently on the last flash built for that instance. That may be another variant (`--unprobed` after `fresh`, or the reverse).
  - The fault suite's own Instance.reset uses `check=True` and raises instead (check.py `self.sh("flash", ..., check=True)`).
- **Show:**
  ```
  grep -n "subprocess.call" tools/repo/attended_bekensim.py
  grep -n '^FLASH=\|cp "$from" "$STATE/flash.bin"' tools/espressif/emulator/esp8266/esp8266-emu.sh
  ```
- **Fix:** Make `Bekensim.call` return the exit status, and have `fresh` fail the scenario as a harness error when `flash` fails (return 125 as prepare does, or raise). S2's fix makes this fall out.

### S2. The attended engine's fresh start re-implements Instance.reset and has drifted: it ignores AUTOFLASH_ESP8266_EMU_STOCK_APP

- **Where:** tools/espressif/emulator/esp8266/attended_engine.py:65-75, compared with tools/espressif/emulator/esp8266/check.py Instance.reset (the `--app` from STOCK_APP_SETTING for every fresh start but user2's).
- **The problem:** The docstring says the fresh start is "the fault suite's Instance.reset, its own sign-in left out", but the code builds the flash by hand.
  - With AUTOFLASH_ESP8266_EMU_STOCK_APP set, the fault suite and the check run the earlier app, but the attended S20 runs the published release. One harness with two engines should start the same device.
  - It also has no `check=True` (S1).
- **Show:**
  ```
  grep -n "STOCK_APP" tools/espressif/emulator/esp8266/check.py tools/espressif/emulator/esp8266/attended_engine.py
  ```
  The second file has no match.
- **Fix:** Factor the fresh branch of check.Instance.reset into one function (flash options, STOCK_APP `--app`, `check=True`, offer). Call it from both reset and the engine's `fresh`. The engine then only leaves out writing tool.env.

### S3. The write table's journal walk is not checked for batches of fresh-start routes, but the docs say a batch checks it

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:996-997 (needed_starts) and :988-993 (start_problem), against docs/testing.md "The table held to what is written".
- **The problem:** `walk_problem` runs only through `start_problem` of a saved start (tasmota, esphome, tasmota2), and only for the starts a batch's scenarios need.
  - A batch or gate list made only of routes from `sonoff`, `unprobed`, `sonoff2` or `unprobed2` needs no saved start, so no journal is walked. The write cuts then run against a table that may be stale.
  - The docs say: "A saved start whose routes' kept journals the table no longer holds is not ready (start_problem), so starts --check and a batch say so too."
- **Show:**
  ```
  PY -c "
  from tools.espressif.emulator.esp8266 import fault_suite as f
  print(f.needed_starts([s for s in f.scenarios() if s['route'].startswith(('sonoff>','unprobed','sonoff2','unprobed2'))]))"
  ```
  This prints `{}`.
- **Fix:** Have needed_starts add the saved start whose PREP chain walks each scenario's route (from chain_routes) whenever the todo has a write cut (a `part`). Alternatively, check walk_problem for every route in the todo, in the batch, before anything runs. Add a test.

### S4. The suite-side arming mode is dead code: no suite asks for it

- **Where:** tools/beken/emulator/fault_suite.py:2297 (CUT_ARMING) and :2442-2456 (the `how == "suite"` branch of arm_cut). It is documented in docs/testing.md ("`CUT_ARMING`, or the cut's own `arm`, "suite" to arm it from the suite instead").
- **The problem:** The ESP8266 `cut_of` never returns an "arm" key, the Beken suite has no write cuts, and CUT_ARMING is never set to anything but "emulator". Only `test_arming_from_the_suite_waits_for_the_mark_here_then_arms` reaches the branch. AGENTS.md and CONTRIBUTING.md ask for no dead code.
- **Show:**
  ```
  grep -rn '"arm"\|CUT_ARMING' tools/ | grep -v "^tools/beken/emulator/fault_suite.py"
  ```
  This finds nothing.
- **Fix:** Remove the "suite" branch, CUT_ARMING, the `arm` key, the test and the docs sentence. Arming is always in the emulator.

### S5. Planned work is noted in code, not in bw

- **Where:** tools/repo/fault_coverage.py:115-117: "its scenarios are a follow-up of their own, to be filed". The `fallback` NOT_YET cell at :110-113 also names no issue.
- **The problem:** AGENTS.md says planned work lives only in bw. The ESP8266 stale-record cells and the I2 fallback cell both point at follow-ups that do not exist. The issue's last comments list them as "Cells NOT_YET needing a home".
- **Show:**
  ```
  grep -n "to be filed\|is to come" tools/repo/fault_coverage.py
  ```
- **Fix:** The orchestrating session opens the two issues. The comments (and NOT_YET's grouping) then name them, as the yvi, 5z2 and jve cells do.

---

## Nits

### N1. Part.at is never set or read

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:220-222.
- **Show:** `grep -n "\.at\b" tools/espressif/emulator/esp8266/fault_suite.py` finds only `high.at` and `link.at`.
- **Fix:** Remove the field and its comment. cut_address computes the middle itself.

### N2. Test-only keys in fault_points.cut_at

- **Where:** tools/repo/fault_points.py:388-390, the `spec["control_port"]` and `spec["control_port_file"]` keys.
- **The problem:** Only tests/repo/test_fault_points.py passes them. Production uses DEVICE_CONTROL_PORT or /state/control-port.
- **Show:**
  ```
  grep -rn 'control_port_file\|"control_port"' tools tests
  ```
- **Fix:** In tests, patch os.environ["DEVICE_CONTROL_PORT"] and fault_points.CONTROL_PORT_FILE instead.

### N3. AFTER_COMMIT's event names are typed by hand, and no test ties them to the phases the routes emit

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:560-562.
- **The problem:** The tool emits phases as f"{name}-restart" (routes/esp8266/helper.py:592, helper_steps.py:378). A rename leaves these scenarios NOT-REACHED for ever. That is safe, but nothing catches it.
- **Show:**
  ```
  grep -rn "AFTER_COMMIT" tests/
  ```
  This finds no test of the names.
- **Fix:** Derive the names from the plans' names already in sequences(), as `<plan.name>-restart`, or test each against the plan names.

### N4. The ESP8266 report(suite=None) ignores its parameter, and the module repeats local `import time`

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:1169 (report), and the local imports at :752, :1036 and :1122.
- **The problem:** The parameter exists only because runner.main passes `suite=`.
- **Fix:** Name it `_suite`, or drop it and have runner.main not pass `own` to report. Import time at the top.

### N5. _each_ones keeps the first family's reason for a shared key and silently drops the others'

- **Where:** tools/repo/attended_suite.py:275.
- **The problem:** `families, said = found.get(key, ((), why))` takes the second engine's `why` and discards it. Today both "tasmota password" reasons are equal. If they differ later, one is lost unseen.
- **Fix:** Refuse differing reasons with a ValueError, or keep them all.

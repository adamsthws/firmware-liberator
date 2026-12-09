# Review round 3: branch esp8266-fault-suite (tip 3026c2ca9, 14 commits on main)

Read-only review. No emulators, test machines or unit suites were run. The
commands below run from the worktree's root.

Counts: 1 bug, 2 should-fix, 4 nits.

What holds (checked, nothing to report):

- **Beken verdicts are unchanged.** Beken's `bricked()` is always False and
  `device_ended` is never set for it, so `bricked_now`, `look_before_run` and
  the end-of-scenario brick look leave its verdicts as they were.
  `start_held` is None there.
- **The Espressif suite's verdicts are the same.** `brick_verdict`,
  `revive_problem` and `UNSEEN_OFF` are the same rules moved into
  `fault_verdicts`.
- **A revive's device is never judged bricked while it is kept off.**
  `end_if_bricked` waits for `watch.settled`, and the recovery loop runs only
  after `settled.wait`.
- **A timed deviceoff switches the device on again before any brick look.**
  `cut_power` blocks until then.
- **A device that never lost power is judged bricked only on a refused
  flash.** See nit 1.
- **The ESP8266 ESPHome is not judged bricked falsely.** The S20's ESPHome has
  `logger: baud_rate: 0`, but a kept emulator log shows it printing `SDK ver:`
  after eboot, which `STARTED` matches.
- **Ordering and coverage.** The ordering fix and the `PYTHONHASHSEED` test
  hold, the gate declaration and `NOT_GATED` are right, and
  `suite_coverage.FAMILIES` includes esp8266.
- **No private data.** The diff holds only made-up identifiers
  (`12:34:56:ab:cd:ef`, `12-34-56-ab-cd-ef`).

---

## Bug

### 1. Three cancel-switch scenarios can never pass on the ESP8266

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:584 (and `OTHER`
  at :150).
- **Claim:** `scenarios()` adds `("cancel", "switch")` at every destructive
  step of a route whose target is in `OTHER`, as the Beken and ESP32 suites
  do. But no move between Tasmota and ESPHome is built on an ESP8266:
  `steps_for("esphome", "tasmota")` is `[MOVE_NOT_BUILT]`, which raises
  `NothingWritten`.
- **Why they fail:**
  - At W2 (STILL_ON on the direct route, so the fault lands as W2 begins,
    after W1 has committed Tasmota) and at F4, the device already runs
    Tasmota (Tasmota lite at W2 from `unprobed`).
  - After Ctrl-C twice, the person's run to ESPHome is refused ("cannot
    switch to"). The runner then reruns with `--new` (`step_scenario`), and
    that run meets M0 and writes nothing.
  - `route_after` judges the scenario as `sonoff>esphome`. It never converts,
    so the verdict is FAIL every time.
- **Effect:** the issue's done criterion, every scenario passing in one run,
  cannot be met. All three ids are in `list quick` too.
- **Shown by:**

  ```sh
  .venv/bin/python -c "
  from tools.espressif.emulator.esp8266 import fault_suite as s
  from tools.autoflash.routes import esp8266 as r
  q = {sc['id'] for sc in s.scenarios(quick=True)}
  for i in ('sonoff>tasmota:W2:cancel-switch', 'sonoff>tasmota:F4:cancel-switch', 'unprobed>tasmota:W2:cancel-switch'):
      print(i, i in q)
  print(r.steps_for('esphome', 'tasmota'))"
  ```

  This prints True three times, then `[('M0', 'A move between converted
  firmwares', ...)]`.
- **Fix:**
  - Offer cancel-switch only at steps where the device still runs Sonoff's
    firmware or the installer, before the target firmware is committed (W1,
    I1, B2, L1). Leave out W2 and F4 on the routes to Tasmota.
  - Alternatively, judge a refused move there as the expected outcome.
  - Record the cell's reason (no Tasmota/ESPHome move on an ESP8266, as
    `move-not-built` says) beside `OTHER`, and add a unit test that no
    cancel-switch sits at a step after the target's commit.

---

## Should-fix

### 2. The shared attended engine still runs the tool at a device that never came up

- **Where:** tools/repo/attended_bekensim.py:119-125.
- **Claim:** commit 3026c2ca9 says a failed fresh start now ends 125 in both
  attended engines. `Bekensim.run` does that only for `fresh()`. Two holes
  remain:
  - **The saved-start path ignores its device script's status:**
    `self.call(n, log, environment, "device")` at :123.
  - **The wait for the device is only logged.** `if not self.up(...)` at
    :124 writes "HARNESS: the device did not come up ..." and goes on to run
    the tool.
- **Why it matters for the ESP8266:**
  - `esp8266-emu.sh device` returns as the container starts (the ESP8266
    engine's docstring says so). `up()` (`Instance.ready`) is the only check
    that the device came online.
  - So an S20 whose fresh start, or saved start, never comes online gets the
    attended run all the same. Its failure is then charged to the tool, not
    the harness: the case the commit set out to close.
  - The S61 path keeps the old behaviour for saved starts.
- **Shown by:**

  ```sh
  sed -n 104,135p tools/repo/attended_bekensim.py
  grep -n "returns as the device starts" tools/espressif/emulator/esp8266/attended_engine.py
  ```

- **Fix:**
  - Check the saved start's `self.call(...)` status.
  - Make `not self.up(...)` return `(125, None)` after `self.stop(n)`, as the
    `fresh()` and `prepare()` failures do.
  - Add an engine test for each: a saved start whose script fails, and a
    device not up.

### 3. A cut armed with no run to stop it waits on `docker exec` with no deadline

- **Where:** tools/beken/emulator/fault_suite.py:943-948 (`Instance.in_emulator`),
  called with `run=None` by `Instance.cut_at` (:965) from `keep_cut_off`
  (:2513).
- **Claim:**
  - The loop `while watching.poll() is None` ends only when the
    `docker exec` ends, or when `run` has ended. With `run=None` (the
    keep-off arming) nothing else ends it.
  - A Docker that does not answer the exec hangs `keep_cut_off`, and with it
    the scenario and the batch's worker. That bypasses its
    `started + RUN_LIMIT` deadline and `finish()`.
  - The in-container `limit` does not help: it bounds the watch only once
    the exec has started.
  - Every other Docker call in the runner is bounded (`emulator_harness.answered`,
    DockerSilent). This breaks the rule that no run waits without a deadline.
- **Shown by:**

  ```sh
  sed -n 923,966p tools/beken/emulator/fault_suite.py
  sed -n 2501,2516p tools/beken/emulator/fault_suite.py
  ```

- **Fix:**
  - Give `in_emulator` a deadline of its own, for example `spec["limit"]`
    plus a margin, or a short one for a markless arming.
  - When it passes, touch the stop file, kill `watching` and raise
    `emulator_harness.DockerSilent` (HARNESS-ERROR).
  - Add a test with a Popen that never ends and `run=None`.

---

## Nits

### 1. `REFUSED` judges a device that never lost power bricked, on any bekensim refusal

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:741 and :756-760;
  test at tests/espressif/emulator/esp8266/test_fault_suite.py:405-410.
- **Claim:**
  - With no power loss in the serial, `bricked()` still searches the whole
    log for `REFUSED`. That is deliberate (a software brick), but it is
    against the stated rule that a device which never lost power is never
    judged bricked.
  - `REFUSED`'s second alternative, `[device] bekensim refused how it was
    started`, is the supervisor's line for any refused bekensim option (a
    `--wifi-security` kind, say), not only for a refused flash. A harness
    misstart would be judged BRICK, which is never accepted.
  - The test's fixture uses `[device] restarted`, which the ESP8266
    supervisor never prints: its bekensim runs without `--end-at-reset`, so
    `reset_seen()` is never true.
- **Shown by:**

  ```sh
  grep -n "end-at-reset" tools/espressif/emulator/esp8266/device.py tools/beken/emulator/device_bekensim.py
  sed -n 405,410p tests/espressif/emulator/esp8266/test_fault_suite.py
  ```

- **Fix:**
  - Match only `invalid ESP image magic` for a refused flash.
  - State the rule's exception (a software brick) in `bricked`'s docstring
    and in docs/testing.md.
  - Use a real sequence in the fixture: `[device] halted` then the refusal.

### 2. `bricked()` can run past `end_if_bricked`'s RUN_LIMIT deadline

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:750-767, called
  from tools/beken/emulator/fault_suite.py:2524-2538.
- **Claim:**
  - Each `bricked()` call may block for `BRICK_WAIT` (120 s), so the brick
    look can end up to 120 s past its deadline. It is still bounded.
  - Each look also rereads and searches the whole `serial.log` every 5 s. A
    kept X3 scenario's log is about 27 MB.
- **Shown by:**

  ```sh
  sed -n 741,775p tools/espressif/emulator/esp8266/fault_suite.py
  ```

- **Fix:** pass the remaining time into `bricked`, or cap `BRICK_WAIT` by it,
  and read the serial from the last power-loss offset kept between looks.

### 3. `say_in` repeats `Person.say`

- **Where:** tools/beken/emulator/fault_suite.py:2341-2344 and :1676-1678.
- **Claim:** the two bodies are the same: a time-stamped line appended to the
  scenario's log.
- **Shown by:**

  ```sh
  sed -n 1676,1678p tools/beken/emulator/fault_suite.py
  sed -n 2341,2344p tools/beken/emulator/fault_suite.py
  ```

- **Fix:** have `Person.say` call `say_in(self.log, text)`.

### 4. The write table is the S20's whatever device the suite runs

- **Where:** tools/espressif/emulator/esp8266/fault_suite.py:407 (and `LAYOUT`
  at :117); compare `recipe_of` and `latest` (STATS_DEVICE) and `gate_run`'s
  docstring at :1190.
- **Claim:**
  - `sequences()` builds I1's parts from
    `espressif_images.published_image(DEVICE)`, the S20's ESPHome. The device
    emulated and installed is `STATS_DEVICE`, which
    `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE`, `gate_run` and `remote_tree.py prep
    --device` may set to another ESP8266 kind.
  - Prep's journal walk would refuse the mismatch, so nothing wrong is run.
    But the suite says it takes any ESP8266 kind when, in practice, only the
    S20 can pass its prep.
- **Shown by:**

  ```sh
  grep -n "published_image(DEVICE)\|LAYOUTS\[DEVICE\|STATS_DEVICE" tools/espressif/emulator/esp8266/fault_suite.py
  ```

- **Fix:** build the table from `STATS_DEVICE`, or refuse any kind but
  `DEVICE` in `check.suite_device()` for the fault suite and say so.

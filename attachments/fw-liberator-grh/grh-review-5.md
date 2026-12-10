# fw-liberator-grh: review 5 (branch esp8266-fault-suite, tip ffe100563)

Scope: `git log main..esp8266-fault-suite`, weighted to
`git diff backup/esp8266-fault-suite-before-review4-2026-12-10 esp8266-fault-suite`.
Commands run from the branch's worktree. Read-only; no tests or emulators were run.

Counts: 1 bug, 4 should-fix, 4 nits.

---

## Bug

### B1. "Convert another device" keeps the last run's `--device-mac`, so the next device is never the one converted

- **Where:** `tools/autoflash/cli.py:789` (`next_device`). Also `cli.py:775` (`same_device`), which is correct as it stands because it is the same device.
- **Claim:** `next_device` clears `args.device_ip` and sets `args.new`, but leaves `args.device_mac`. `Context(args)` then sets `device_mac_given` again (`context.py:90`), so the next device's run is still limited to the first device:
  - `source.find_current_firmware`'s `search()` drops every device found but that MAC (`source.py:104-109`);
  - A1 (`account.find_account_device`, `account.py:237-244`) keeps only that MAC, and raises NothingWritten for any other device.

  So after an attended `run --device-mac A`, choosing "Convert another device" in What next:
  - cannot convert device B;
  - offers device A again in CHOOSE, which is now converted;
  - takes A from the account if A is still listed there.

  That breaks "the tool never acts on a device the person did not mean". `--device-mac` is allowed on attended runs (`cli.py:600-605` refuses only a non-run command and `--device-ip`).
- **Shows it:** `sed -n 783,797p tools/autoflash/cli.py; sed -n 86,91p tools/autoflash/context.py; sed -n 236,245p tools/autoflash/account.py`
- **Fix:** In `next_device`, set `args.device_ip, args.device_mac, args.new = None, None, True`. Add a test beside `AnotherDeviceTests` (tests/autoflash/test_cli.py) asserting that the next Context has `device_mac_given is None`.

---

## Should-fix

### S1. `--device-mac` is not enforced on a run that is carried on, so "and no other" does not hold

- **Where:** `tools/autoflash/cli.py:206-208` (`requested` returns early), `cli.py:218-221` (the MAC filter applies only when not `ask`). Also `source.py:403-411` and the help text at `cli.py:530`.
- **Claim:** The help says the MAC is "the device the run is for, and no other". But:
  - (a) An attended `run --device-mac A` still offers every unfinished run in the menu, of any device. If the person picks device B's run, B is carried on: a kept route never reaches `find_current_firmware`, and nothing compares `device_mac_given` with the run's `device_mac`.
  - (b) `--run NAME --device-mac A`, where NAME is B's run, carries on B without a word.
  - (c) In the attended twin case (`named` given, two left devices share the network name), `ask_which_installer` offers the twin too, and taking it runs on a device other than the one named.
- **Shows it:** `sed -n 204,230p tools/autoflash/cli.py; grep -n "device_mac_given" -r tools/autoflash`. The grep shows it is read only in source.py's search and installer code and in account.py.
- **Fix:** One check, after the run is resolved: if `args.device_mac` is set and the run's recorded MAC (`records.mac_of_run(dir)` or `state.input("device_mac")`) is another device's, refuse before Context. Also either filter the attended menu by the MAC, or keep the menu and refuse a run of another device. In `ask_which_installer`, offer only `named` when it is given (or stop, as unattended does). Test each case.

### S2. Another device's eWeLink name goes unscrubbed into the run's log, and into the stop's text

- **Where:** `tools/autoflash/routes/source.py:353-360` (`described`), used in `UNNAMED_INSTALLER`, `SHARED_NETWORK`, `installer_seen_instead` and the `ask_which_installer` options.
- **Claim:** `described()` reads `ewelink_name` from `records.read_device(mac)` and writes it into Abort text and menu options. The log's scrub (`output.scrub`) hides only values registered with `output.private` and the shapes in `_PATTERNS`.
  - An eWeLink name is registered only when the account is read (`account.py:99`).
  - `find_current_firmware` runs before A1 signs in, so the name, which the person chose (it may be a person's or room's name), is written to `run.log` in clear.
  - The run asks people to attach that log to an issue (`report.ask_for_an_issue`).
  - The MAC in the same lines is scrubbed, because `_PATTERNS` matches it.
  - Every other place this tool prints an eWeLink name has registered it first.
- **Shows it:** `sed -n 353,360p tools/autoflash/routes/source.py; sed -n 92,101p tools/autoflash/account.py; grep -n "output.private(" -r tools/autoflash/routes`. The last grep returns nothing under routes.
- **Fix:** In `described()`, call `output.private(name, "device-name")` before using the name. Add a test that the Abort text in `output.scrub` has `<device-name>`.

### S3. Any network with the installer's name is taken for the installer, though the mover and Tasmota's Safeboot use the same name

- **Where:** `tools/autoflash/routes/source.py:340-349` (`installer_seen`) and `:412-422` (source recorded as "installer"). Context: `tools/autoflash/names.py:15-21`.
- **Claim:** `installer_on_its_network` decides "installer" from the SSID alone. `names.py` says the mover also raises `autoflash-recovery-CDEF` when it cannot join the Wi-Fi ("the open network the installer and the mover raise"). The ESP32 fault suite says Tasmota's Safeboot comes up "under the installer's name" (`tools/espressif/emulator/fault_suite.py:653-657`).
  - Take a run begun anew (`--new`, or "Start a new conversion") on such an ESP32 device left part way.
  - It records `source = "installer"` and `device_kind` without anything having answered as the installer.
  - So it goes on the installer's route for a device on another firmware.
  - Before this branch, the same case was taken for Sonoff's firmware.
  - No test covers a mover or Safeboot network seen here.
- **Shows it:** `sed -n 15,21p tools/autoflash/names.py; sed -n 650,657p tools/espressif/emulator/fault_suite.py; sed -n 396,422p tools/autoflash/routes/source.py`
- **Fix:** Take it for the installer only where that is shown. Options:
  - join and ask `/info` (the helper's chip and record) before recording the source;
  - or limit the scan to devices whose last run stopped where the installer is what runs (from that run's steps);
  - else return None and say what was seen.

  Add a test with the last run past the mover step.

### S4. The ESP8266 suite names the device on every run, so a person's usual unattended run is no longer tested there; the Beken engine does not do the same

- **Where:** `tools/espressif/emulator/esp8266/fault_suite.py:1412-1419` (`Instance.tool`). The shared runner is `tools/beken/emulator/fault_suite.py:996`.
- **Claim:** Every ESP8266 run but a readout now gets `--device-mac`. That changes the shared code's behaviour for the whole suite:
  - `search()` filters by MAC;
  - A1 filters by MAC;
  - `resolve_run_name` filters by MAC;
  - and the installer is adopted silently.

  No ESP8266 scenario now runs the path a person takes without the option. The docstring says only stopped-user2's run needs it ("as a person's run unattended must to carry on from the installer"). The Beken engine, on the same runner `tool`, passes none, so the two engines now run the shared code differently. This is not "one harness, two engines".
- **Shows it:** `sed -n 1412,1419p tools/espressif/emulator/esp8266/fault_suite.py; grep -n "device-mac" tools/beken/emulator/fault_suite.py`. The grep returns nothing.
- **Fix:** Name the device only for runs begun anew from a STOPPED start that leaves the installer on its own network (stopped-user2), or only for the run that follows one. Make it a runner option both engines share (for example `tool(..., named=True)`), not an ESP8266-only override. Keep one scenario that expects the unattended UNNAMED stop.

---

## Nits

### N1. The docs claim more than the code does when two devices' networks have the same name

- **Where:** `docs/unattended.md:67`, `CHANGELOG.md:711-712`.
- **Claim:** unattended.md says "With `--device-mac` the run is for that device alone, wherever it is found". But an unattended run that names a device still stops when another left device's network has the same name (`source.py:403-408`, SHARED_NETWORK). The CHANGELOG's "unless you say which" reads as if `--device-mac` were a way to say which. It is not: only a person at the computer can.
- **Shows it:** `sed -n 400,408p tools/autoflash/routes/source.py`. Also the `named in (None, MAC, TWIN)` subtest in `tests/autoflash/routes/test_source.py`.
- **Fix:** Say it plainly: "two devices whose networks share a name stop an unattended run even with `--device-mac`: run it with someone at the computer".

### N2. The scan is said to take a few seconds, but it can take a minute, with nothing on screen

- **Where:** `tools/autoflash/routes/source.py:145` → `installer_seen`; also `installer_seen_instead`. The timings are in `tools/autoflash/hostsys.py:883-921`.
- **Claim:** The scan is bounded: `find_ssid` waits up to 20 s for each scanner, with 3 scanners tried on Linux, and up to 20 + 40 s on macOS. But it runs outside `output.working(...)`, after the "Looking for supported devices" spinner has gone, so the screen is still meanwhile. The CHANGELOG says "a scan of a few seconds".
- **Shows it:** `sed -n 883,921p tools/autoflash/hostsys.py; sed -n 120,146p tools/autoflash/routes/source.py`
- **Fix:** Wrap the scan in `output.working("Looking for this tool's installer on its own network...")`, and drop "of a few seconds" from the CHANGELOG.

### N3. A5's installer errors are worded as write errors, and its cut-off hint leaves out the installer's own network

- **Where:** `tools/autoflash/routes/esp8266/sonoff.py:538`, `tools/autoflash/routes/esp8266/__init__.py:192`.
- **Claim:** A5 now reaches and reads the installer under `@said_cut_off`. A HelperError there, for example a `read_checked` mismatch in `kept_on_installer`, is reported as "the installer did not take the write", though A5 only reads. `step_files` is not in `OWN_NETWORK_STEPS`, so `runner.cut_off_hint` leaves out the installer's own network for a cut at A5.
- **Shows it:** `sed -n 205,220p tools/autoflash/routes/helper_steps.py; sed -n 192,193p tools/autoflash/routes/esp8266/__init__.py`
- **Fix:** Add `sonoff.step_files` to `OWN_NETWORK_STEPS`, as it now goes through the installer on a run begun on it. Word said_cut_off's Transient so it does not assume a write, or give A5 its own wording.

### N4. DRY

- **Where and claim:**
  - `account.py:237` reads `getattr(ctx, "device_mac_given", None)`, where `source.named_mac` exists for that (`source.py:327`).
  - `ask_which_installer` calls `described(ctx, mac)` twice for each option (`source.py:445`), and each call reads records and runs.
  - `sonoff_without_backup` (`routes/esp8266/__init__.py:282-292`) asks `/info` twice: once through `helper.restarts_into_sonoff`, then again through `Helper(host).info()`. A5 instead reads `fallback_address` from a single `/info`. Each request can wait up to 60 s, the Helper's default timeout.
- **Shows it:** `sed -n 236,238p tools/autoflash/account.py; sed -n 439,449p tools/autoflash/routes/source.py; sed -n 282,292p tools/autoflash/routes/esp8266/__init__.py`
- **Fix:**
  - Use `source.named_mac(ctx)`, or move the accessor to Context.
  - Build each option from a single `described` value.
  - Read `/info` once and test `fallback_address(info)`, as `step_files` does.

---

## Checked and found sound

- **`--device-mac` checks:**
  - refused with a command other than run, and with `--device-ip`;
  - refused when not a MAC;
  - normalised before use;
  - account MACs are normalised the same way, so the comparison holds.
- **A plain run with neither option and no left-part-way device:** no scan, as before. Where this computer has one left part way: one bounded scan, and only then. A run for a device on Sonoff's firmware goes on as before unless that device's installer network is up.
- **`--device-ip` with nothing answering:** stops, saying where the installer was seen, and never takes it.
- **`written_last` and `kept_elsewhere`:** walk `device_runs`, which excludes the current run. `kept_before_reset` now keeps what it found elsewhere in the run's state too.
- **The computer.sh test fix:** it resets SIGINT and SIGQUIT in the child (the cause was a disposition inherited from the test process). The script change is a comment only.

# fw-liberator-grh review 4: branch esp8266-fault-suite at 249b49246

Scope: `git log main..esp8266-fault-suite` (23 commits). I looked hardest at
the commits since 7bb556214 (fa5c66dc7 through 249b49246).
`git range-diff` against `backup/esp8266-fault-suite-before-installer-2026-12-10`
shows that of the older commits, only 2, 4-7, 16 and 19 changed. Those changes
follow on from the installer route: the cancel-switch list and the suite's
`backup_whole`.

Commands run from the worktree. Line numbers are at 249b49246.

Counts: 1 bug, 2 should-fix, 4 nits.

---

## Bug

### B1. A run begun anew can take another device's installer, unasked, even with `--device-ip` given

- **Where:** `tools/autoflash/routes/source.py:73` (the `--device-ip` branch),
  `:139` (the search branch) and `:321-348` (`installer_on_its_network`).
- **Claim:** Nothing answers on the home network (or at the address given with
  `--device-ip`). `find_current_firmware` then scans for the installer network
  of *every* device whose latest run on this computer is an unfinished
  conversion or a readout. It takes the first one it finds as this run's
  device, and asks nobody, attended or not:
  - It overwrites `device_mac`.
  - It files the run under that device (`runs.file_device`).
  - It returns `"installer"`.
- **Why it matters:** This used to be the "nothing found: Sonoff's firmware,
  found through eWeLink" path. It is the usual path for a person converting a
  *new* device. Suppose a device left part way earlier (device A) sits powered
  nearby, its installer up on its own network. A run meant for a fresh device
  (device B) now converts A instead.
  - With `--device-ip` the person named B's address. Before, nothing answering
    there gave the Abort "nothing answers at …". Now the run goes on with A.
  - Unattended, nothing stops it.
  - Where A's last run here was a readout, the run for B aborts with
    `INSTALLER_LEFT_ON_ITS_NETWORK`.
  - Two "left" devices whose MACs end in the same two bytes have the same
    network name. `next(...)` over `sorted(known_macs())` then picks the
    sorted-first MAC, which may not be the device that is up.
  - This is an unstated behaviour change on ESP32 and Beken devices too.
  - The unit test pins the `--device-ip` override as intended:
    `test_with_its_address_given_and_nothing_there_too`.
- **Show it:**
  `sed -n 70,75p tools/autoflash/routes/source.py; sed -n 321,348p tools/autoflash/routes/source.py; grep -n "test_with_its_address_given_and_nothing_there_too" -A3 tests/autoflash/routes/test_source.py`
- **Fix:**
  - With `--device-ip`: scan only where the given address's MAC (or the run's
    `device_mac`) is the left device's. Otherwise keep the "nothing answers"
    Abort.
  - Without it:
    - Attended, ask before adopting ("The device on this tool's installer,
      autoflash-recovery-CDEF, or a device still on Sonoff's firmware?"), as
      `CHOOSE` does for found devices.
    - Unattended, stop and name both choices rather than guess.
  - Refuse when more than one left MAC matches the network found.
  - Say the scan's cost and the new behaviour in the CHANGELOG line.

---

## Should-fix

### S1. F4's identity from "the last run" is read from the latest run only and never kept, so a second stop loses it

- **Where:** `tools/autoflash/routes/esp8266/tasmota.py:459-492`
  (`kept_before_reset`, `kept_elsewhere`) and
  `tools/autoflash/routes/source.py:414` (`last_run_of`).
- **Claim:**
  - `kept_elsewhere` reads `KEPT_IDENTITY` from `source.last_run_of(ctx)`
    alone. That is the latest run of the device that recorded its kind, not
    the latest that holds `KEPT_IDENTITY`.
  - Where Rule3 is already empty (`kept_in_settings` answers `None`),
    `kept_before_reset` returns `kept_elsewhere(ctx)` without writing it into
    this run's `KEPT_IDENTITY`.
- **Scenario:**
  1. Run 1's F4 is cut after Reset 4, so its identity is in run 1's state.
  2. Run 2 (`--new`, on the untemplated Tasmota) stops at A4 or W2, before F4,
     or in F4 after its own Reset 4.
  3. Run 3's `last_run_of` is run 2. Run 2 has no `KEPT_IDENTITY`, and there is
     no backup, so the identity comes back `None`. F4 goes on and keeps none.
- **Result:** The way back without a backup then rests on the eWeLink record
  alone. The device's identity was on this computer and was dropped silently.
- **Show it:**
  `sed -n 459,492p tools/autoflash/routes/esp8266/tasmota.py; sed -n 414,435p tools/autoflash/routes/source.py`
- **Fix:**
  - In `kept_elsewhere`, walk this device's runs newest first and take the
    first `KEPT_IDENTITY` (not only `last_run_of`'s).
  - Whatever it finds, `set_input(KEPT_IDENTITY, …)` in this run before the
    reset, as the Rule3 branch does.
  - Test: three runs, the middle one stopped before F4.

### S2. `sonoff_without_backup` for an ESP8266 installer asks an address that is not set, and does not count what R1 would use

- **Where:** `tools/autoflash/routes/esp8266/__init__.py:270-285`.
- **Claim:**
  - Found on its own network (`installer_on_its_network`), the installer has
    no `device_ip`. `reach` never sets it for `SETUP_HOST`, and `adopt_device`
    is not called.
  - So `helper.restarts_into_sonoff("")` waits 10 s for its timeout and
    returns `False`. This computer is not on the installer's network at
    `settle_route` time either, so the answer could never be right there.
  - For source `"installer"`, the identity kept in the firmware's settings
    (which `sonoff.rebuilt_from` reads through the installer) is never
    counted.
  - So with no backup and no eWeLink record, `choose_route` aborts: "it keeps
    no Sonoff identity, and its eWeLink account has no record of it". R1
    could have gone back in that very case: `into_whole_sonoff` with Sonoff
    whole, or `rebuilt_from` with the identity in the settings.
- **Show it:**
  - `cd <worktree> && python -c "import time;from tools.autoflash.routes.esp8266 import helper;t=time.time();print(helper.restarts_into_sonoff(''), round(time.time()-t))"`
    prints `False 10`.
  - `sed -n 266,285p tools/autoflash/routes/esp8266/__init__.py`
- **Fix:**
  - For source `"installer"`, return a "decided at R1" answer: R1 restarts
    where Sonoff's firmware is whole, else rebuilds from what the installer
    keeps or the account's record. R1 already raises `NothingWritten`, with
    the device left on the installer, where none is had. At the least, skip
    the probe where `device_ip` is unset.
  - Count the identity kept in settings for `"installer"` as the other
    sources do, or say why not.

---

## Nits

### N1. N1 on a run begun on an installer found on its own network waits up to 180 s first

- **Where:** `tools/autoflash/routes/esp8266/helper.py:203`
  (`step_installer_check` → `helper_steps.wait_for_installer(ctx, STARTS_WITHIN)`).
- **Claim:** `STARTS_WITHIN` (180 s) is meant for an installer B2 has just
  sent. On the `installer` source it is already running. Off the home network
  (the new own-network case), the loop goes on polling the home network, in
  30 s rounds, for the full 180 s. Only then does `reach_bridge` ask to join
  its network.
- **Show it:**
  `sed -n 158,176p tools/autoflash/routes/helper_steps.py; grep -n "STARTS_WITHIN = " tools/autoflash/routes/esp8266/helper.py`
- **Fix:** Skip `wait_for_installer` where `runs.run_source(ctx.state) == "installer"`.

### N2. `under_eboot` names the "firmware written" from the latest run, whatever it was

- **Where:** `tools/autoflash/routes/esp8266/helper.py:183-185`.
- **Claim:** `last_run_of` is the latest run with a kind. Suppose a run in
  between (one that stopped at N1's restart, unattended, NOT_RESTARTED) asked
  for the firmware this run asks for. The next run then says "the firmware
  written before this run was whole … carry on from it", though Tasmota and
  ESPHome differ.
- **Effect:** The words only; the action is a restart either way.
- **Show it:** `sed -n 168,200p tools/autoflash/routes/esp8266/helper.py`
- **Fix:** Take the firmware from the latest run whose W1 or I1 is done.

### N3. 249b49246's commit message is out of step with the code and with a1d084614

- **Claim:** The message says "Five saved by prep … Three made live". It counts
  `stopped-user2` as live because "a run begun anew does not look for it". It
  also says the docs record that as an open gap.
- **The code:** `STOPPED` holds six and `LIVE` two, as testing.md says.
  a1d084614 (earlier in history) closed that gap.
- **Show it:**
  `git show -s 249b49246 | grep -n "Five saved\|Three made live\|does not look for"; grep -n "^STOPPED_STARTS\|^LIVE_STARTS" tools/espressif/emulator/esp8266/fault_suite.py`
- **Fix:** Reword the message. It is unpushed, so amend it with a re-signed
  commit.

### N4. computer.sh's wait reads `/proc/net/tcp` only

- **Where:** `tools/beken/emulator/computer.sh` (the `awk … /proc/net/tcp` loop).
- **Claim:** A connection over IPv6 still closing is not seen, so the computer
  goes at once. Harmless while the emulated devices are IPv4 only, but the
  comment says "none is still closing".
- **Show it:** `grep -n "proc/net" tools/beken/emulator/computer.sh`
- **Fix:** Read `/proc/net/tcp6` too, or say IPv4 in the comment.

---

## Checked and holding

- `back_stages` against every layout:
  - Under boot.bin, sector 0 is never written.
  - Under eboot, boot.bin goes back once, before a move's restart or last.
  - `into_whole_sonoff` is reached only under boot.bin with a CRC-whole,
    non-helper image named by the live parameter (`work_out`).
  - `back_up_from_installer` keeps a read only where that holds, and
    `save_esp8266_backup` never overwrites.
- `installer_routes` picks the ESP8266 helper by kind family. Beken's
  `record_of` keeps its behaviour through `helper_steps.record_of`.
- `--simulate-lost-restart` is hidden, sends no report, and reaches every
  family's restart through `restart_helper`.
- `bridge_networks` gives the same tuples as before. The removed
  `our_setup_networks` and `legacy_setup_network` have no remaining callers.
- `stop_at` and `make_live` are bounded by `at_point`'s RUN_LIMIT and a 60 s
  wait after the kill.
- computer.sh's TCP state codes (04, 0B, 09) and its 30 s cap are right.
- The `## 4.0.0` CHANGELOG section is unreleased (`__version__` 3.3.0).
- The docs examples use the made-up MAC.

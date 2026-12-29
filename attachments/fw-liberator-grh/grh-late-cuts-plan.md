# The two late power cuts, and saved starts that miss a rebuild

Plan for steps 1 and 2 of fw-liberator-grh's status of 29 December 2026.

## 1. A cut after a commit is judged by the device

What the logs show: in all 21 kept runs of `sonoff>esphome:I1@esphome-restart:deviceoff-5`
and `sonoff>tasmota:W1@tasmota-restart:deviceoff-5` (11 to 29 December), the
serial output has the installer's `Restarting on the new partition table.` and
then the power going, with nothing of the new firmware between. The step's end
is told 0.12 to 0.14 s after the restart event. So the cut does come before the
new firmware starts, though after the tool's step.

Change, in `tools/espressif/emulator/esp8266/fault_suite.py` alone (the shared
runner, `tools/beken/emulator/fault_suite.py`, stays as it is):

- The suite runs its `deviceoff` scenarios of AFTER_COMMIT through a function
  of its own (OWN_SCENARIOS), which calls the runner's `step_scenario`.
- One rule for every AFTER_COMMIT cut: where `step_scenario` came to MISTIMED,
  and the serial output shows the installer restarting and then the power lost
  with no start (STARTED) between, the cut counts. The notes say so, and
  `mistimed` goes. No restart line, a start before the power went, or any other
  verdict: left as it was.
- Every other `deviceoff` scenario goes to `step_scenario` unchanged.

Tests: the rule on made-up serial output (counts; started first; no restart
line; power never lost; another verdict kept; a cut that is not after a commit
kept MISTIMED). In the emulator: both scenarios PASS; and with the cut brought
seconds late, once the new firmware has started, MISTIMED.

## 2. A saved start says which build it was made with

`recipe_of` holds version strings only, so a start made before a rebuild under
the same version is taken as ready. It gets the SHA-256 of each of the
installer's links and of the device's ESPHome image, from the pins in
artifacts/firmware.json, as the Beken suite's has its installer's.

Tests: another SHA-256 under the same version makes `start_problem` name the
start as stale; the same one does not. All saved starts are then made again once.

Out of scope: the Beken suite's own recipe for OpenBeken and ESPHome, which
holds versions only too.

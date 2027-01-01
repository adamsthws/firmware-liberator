# Survey for fw-liberator-g6f: questions answered by more than one rule

Read-only, at main 70e694c76. Line numbers are that commit's. Paths without a folder are under
`tools/autoflash/`. E = `tools/espressif/emulator/fault_suite.py`, B = `tools/beken/emulator/fault_suite.py`
(the runner the ESP8266's suite also runs on), X = `tools/espressif/emulator/esp8266/fault_suite.py`,
FV = `tools/repo/fault_verdicts.py`, FP = `tools/repo/fault_points.py`.

"Read" = every side read to the end, callers included. "Run" = confirmed by a local snippet. "Inferred" is said
where it applies. No emulator was started. Not repeated here: what the epic fw-liberator-n4q's first comment
lists, what the branches of fw-liberator-goj and fw-liberator-34s change (checked against their diffs),
fw-liberator-ajn, fw-liberator-qml, fw-liberator-36c; waits' constants go to fw-liberator-grb (listed at the end).

Counts: 5 bugs today (1 safety-adjacent, 4 small), 14 merges worth doing, 5 questions for phase C's core plus
its pair table, 28 left apart, 13 unconfirmed.

## 1. Bugs today

### B1. SAFETY-adjacent (no brick; the device is left on the installer): an Espressif backup is first checked for being one R1 can write back at R1, after the firmware being left is gone

Question: is the backup on this computer fit to put Sonoff's firmware back from?

- ESP8266: asked three times, twice before anything is written: `routes/esp8266/sonoff.py:570 step_files` (A5:
  `kept_backup` :109, the manifest's SHA-256 and MAC, whole flash), `:315 checked_before_sending` (before L2/X3
  send the installer: `kept_backup`, `stock_slot`, chip id, flash id, seal), and at R1.
- Beken: where it is read, `routes/beken/images.py:305 backup_copy` (the manifest's SHA-256, table known), else
  eWeLink's file or the public copy.
- Espressif: only "is there a folder". `routes/espressif/bundle.py:63` (A5: `bool(mac and
  records.find_backup(mac))`), `routes/espressif/sonoff.py:27 sonoff_backup` and `:85 flash_to_restore`
  (existence, then `read_bytes`). Whether it can be written back is `plans.back_to_sonoff`'s to say
  (`plans.py:523-527`: 4 MB, Sonoff's table, exactly one Sonoff app), first called from R1
  (`routes/espressif/helper.py:1072-1079`; `PlanError` becomes `Abort("the backup cannot be written back")`).
  The route from Tasmota is A0, A3, A5, L2, then the helper's steps (run: `routes.steps_of`): L2 sends the
  installer over Tasmota with no look at the backup. Nothing in `routes/` compares `flash.bin` with the hash in
  its `report.json`, and `routes/espressif/installer.py:1299` keeps a backup it says "may not restore".

Met by: a person moving an ESP32 or C3 device from Tasmota or ESPHome back to Sonoff's firmware, whose kept
backup is one C3 warned of, or whose `flash.bin` changed on disk. A5 passes, L2/X3 replaces the firmware, R1
stops, and every run carried on stops the same way until `--new --firmware tasmota|esphome`. `put_back` is not
offered (only for `NothingWritten`, `helper.py:1070`), and the identity the device keeps, which would rebuild
it (`rebuilt_by_helper`), is never tried once a backup folder exists. No test meets it (no scenario puts an
unrestorable backup on the computer: inferred from the suites' tables).

Fix, on its own: one `restorable(ctx)` for the Espressif route (the report's hash, `plans.back_to_sonoff` dry
for either slot), asked at A5 (a refusal there is `NothingWritten`) and again at R1, where a backup refused
falls to `rebuilt_by_helper` or `put_back`.

### B2. An empty MAC normalises to "00", so "no MAC" guards after it never fire (small; run)

`hostsys.normalise_mac("")` returns `"00"` (`hostsys.py:341`; run). `account.device_id` (`account.py:511-526`)
normalises first, then tests `if kept or not mac`: dead with no MAC, so a run whose MAC was never learnt asks
eWeLink (signing in where it must) for a lookup that cannot match. Reached through `account.known_device_id`
and `routes/beken/images.py:163`. The answer is still `""`; the cost is the needless account call. Same
pattern, harmless: `routes/espressif/identity.py:133`. `routes/source.py:929` is not reached with no MAC
(`checks_installer` :868 needs one; read). Fix: `normalise_mac` gives `""` for `""`; a test for each caller.
M5 removes the class.

### B3. An ESP8266's record of its run always says Sonoff's firmware is whole (wording only; read)

`routes/helper_steps.py:409 this_record` never passes `sonoff_whole`, so `run_record.of_run` (:302) writes
`True` after L1 and W1 have written over it. Espressif writes it false first
(`routes/espressif/helper.py:270 write_record`); Beken's is always true on purpose
(`routes/beken/helper.py:62-72`). The ESP8266's decisions do not read it (they ask the installer's fallback
slot, `routes/esp8266/helper.py:163`; the flag's only readers are in `routes/espressif/`). Met by: an ESP8266
run stopped after L1 or W1 and carried on at another computer: `run_record.take` (:405-407) logs "Sonoff's
firmware is still whole on the device" and leaves out "going back to Sonoff will need eWeLink" (whether that
line is right for an ESP8266 was not checked). Fix: `this_record` takes `sonoff_whole` from the family.

### B4. Test tooling: B's apply scenario allows one run more than every other B scenario (read)

B:2205 `apply_scenario` loops `while not converted(log) and runs <= RECOVERY_RUNS + 1` with `runs` from 0: six
runs. The step, bad-image, safe-mode and readout scenarios (B:2279, 2335, 3203) make one run and then loop
`runs <= RECOVERY_RUNS`: five. `RECOVERY_RUNS = 4` (B:532) is "runs after the fault before a scenario fails".
Met by: an apply-cut scenario whose device converts only on the fifth run after the first passes; on any other
point it fails. Neither in-flight branch changes the line. Fix with C1 below, or alone.

### B5. A run that wrote to its device on a route without C2 or B2 is not said to be part-converted (small; run)

`routes.past_the_point_of_no_return` (`routes/__init__.py:342`) is "the family's first sender (C2, or B2) is
done"; `runs.wrote_nothing` (`runs.py:139`) is "no writing step begun". Run on a made-up record of a run from
Tasmota to ESPHome with L2 done: `wrote_nothing` False, `source.leaves_part_way` True,
`past_the_point_of_no_return` False, as that route has no C2; the same for C2 cut part way ("attempted"). Met
by: a person at the unfinished-run menu, whose device is on the installer with its Tasmota gone:
`cli.describe_run` (:122) leaves out "past the point of no return", the menu's help line (:268) is not shown,
and `cli.remove_run` (:306) removes the record without its "This device is part-converted" warning. Fix with
M2, or alone: the three callers ask `wrote_nothing`.

## 2. Merges worth doing, most valuable first

Each is sized to be one small issue. "Saves" is a rough count of lines.

### M1. SAFETY class. One rule for where the run's device is now, used by every step

`join.DeviceFinder.poll` (`join.py:138`) is the held rule: the recorded address only where it pings and no
other MAC is seen there (`another_there` :153), else a sweep by MAC. `routes.hold_to_its_device`
(`routes/__init__.py:399`) applies it once, as a run is carried on. Inside a run, steps answer it five other
ways (read):

| Rule | Places |
| --- | --- |
| recorded address first, `poll` only if none; no `another_there` | `routes/espressif/installer.py:315 back_on_sonoff`, `:508 gone_back`, `routes/espressif/evidence.py:95 evidence_by_what_answers` |
| recorded address only | `routes/espressif/evidence.py:25 helper_answering`, `:36 evidence_esphome_installed`, `routes/helper_steps.py:149 evidence_installer_sent`, `unlock.py:359 unlock_esphome` |
| `poll` first, else recorded; no `another_there` | `routes/beken/evidence.py:67 evidence_installed`, `routes/arrival.py:374 still_on_sonoff` |
| `poll` only | `routes/helper_steps.py:244 found_running`, `routes/espressif/onward.py:63 helper_running`, `routes/espressif/evidence.py:51` |
| recorded, then `poll` moves it, in a loop | `join.wait_for` (:625), `routes/espressif/arrived.py:98`, `routes/arrival.py:449` |

Bug today: not shown. What the code allows: `gone_back` asks the recorded address whether it is ESPHome with no
MAC check, and on yes `resend_if_gone_back` sends the installer again (X3) to that address. For another device
to be sent it, the run's device must lose its address to another ESPHome that takes the same key, inside one
run: unlikely, not reproduced. Likelier and milder: `back_on_sonoff` true of another Sonoff device at a stale
address makes R1 say "already_back", which R2 then contradicts.

Merge: `ctx.finder.where()` (poll, else the recorded address only when `not another_there()`), used by every
place above. Saves about 25 lines and five rules. Risk: an evidence check that today answers from an address
that does not ping would say "cannot tell" and the step is done again, which each step survives.
Done when: no step in `routes/` reads `state.input("device_ip")` to decide what the device runs or to send to
it except through the one helper, held by a test over the source; and a test runs each evidence function and
`gone_back` with another MAC at the recorded address.

### M2. SAFETY class. One reading of "this computer's latest run of the device, and how it left it"

The class fw-liberator-0cj fixed twice. Five walks over the runs, each with its own rule for which run counts
(all in `routes/source.py`; read):

| Walk | Passes over | Takes |
| --- | --- | --- |
| `latest_run` :349 (`last_word`, `left_unfinished`, `refuse_silent`, `check_on_sonoff`) | unreadable; a firmware or route this release has not (`KeyError` too); a run from Sonoff's that wrote nothing and has no A1 | a readout, any run not from Sonoff's, A1 done, or wrote |
| `last_run` :978 (`installer_left_by`, `left_part_way`, `installer_on_its_network`) | unreadable; no route; a run with neither `source` nor `firmware` | a readout; else "conversion" if not finished, whether or not it wrote |
| `left_on_esphome` :253 | unreadable; wrote nothing | the first that wrote |
| `device_runs` :1035 (`kind_left_part_way`, `described`) | unreadable only | every run; none where the MAC is not known |
| `converted_here` :999 | this run, unreadable | any device's run with a firmware |

And "did the run change its device" three ways: `runs.wrote_nothing` (`runs.py:139`: any writing step begun),
`cli.wrote_to_device` (`cli.py:145`: its negation written out again, identical today), and
`routes.past_the_point_of_no_return` (`routes/__init__.py:342`: the family's first sender, C2 or B2, done).

Differences that show (run, on made-up run records):
- A run from Tasmota to ESPHome with L2 done: `wrote_nothing` False, `leaves_part_way` True,
  `past_the_point_of_no_return` False, as its route has no C2. So `cli.describe_run` (:122) leaves out "past
  the point of no return" and `cli.remove_run` (:306) removes its record without the "This device is
  part-converted" warning. The same for C2 cut part way ("attempted"). This is B5.
- A run that recorded `source` and stopped before writing (from Sonoff's with no device found, or from a
  whole Tasmota before A3): `last_run` says "conversion", `leaves_part_way` says no, `latest_run` passes the
  first over. So `installer_left_by` (:623) would carry an installer on as that run's conversion where
  `left_unfinished` says nothing was left. Not a bug shown: on one computer no order of runs was found that
  files such a run under the device while a readout's installer is still on it (read, `account.step_pair`,
  `adopt_device`, `installer_on_its_network`); two computers can (inferred).
- With no MAC, `left_on_esphome` compares `mac_of_run(...) != None` and so reads runs filed under no device;
  `device_runs` yields none. Not reached today: `adopt_device` stops such a run first (read).

Merge: one `LastRun` record built once per device (the run, readout or conversion, wrote, finished, firmware,
source) by one walk with one pass-over rule; the five walks become reads of it;
`past_the_point_of_no_return` is defined from `wrote_nothing` and the run's source; `cli.wrote_to_device`
calls `runs.wrote_nothing`. Saves about 50 lines. Risk: medium; `installer_left_by` and `refuse_silent` decide
whether a silent device is taken for one on Sonoff's firmware, so every change of which run counts needs its
reason. Done when: one function walks the runs; a table test runs every kind of earlier run (none, got
nowhere, found whole and stopped, wrote and stopped, finished, readout, unreadable, another release's) through
every caller; the menu's warning follows `wrote_nothing`.

### M3. The first send through eWeLink is judged by the delivery's record, not by the sender's words

Question: was the file sent, fetched whole, is the device busy, send again or stop?

- In process, by `ota_push.Delivery`: `routes/helper_steps.py:45 send_installer` (B2 on the ESP8266 and
  Beken) and `readout_beken.py:221 deliver_readout`.
- By a subprocess's exit status and printed words: `routes/espressif/installer.py:183 step_bridge` (C2;
  `output.tool_said("Served /user")`, `"did not request every"`, `"offline in eWeLink"`,
  `f"error {ota_push.BUSY}"`, `"; refusing"`, :137-282) and `readout_espressif.py:214-252 read_out`. The
  subprocess, `tools/espressif/serve_tasmota_ota.py`, calls the same `ota_push.deliver`.

Rules that differ (read): cut part way is `StoppedPartWay` in B2 and `Abort` in C2; busy is a regular
expression on the error in one and a substring of any output line in the other; B2 raises `KeyboardInterrupt`
on `delivered.interrupted`, C2 sees exit 1 and first asks `evidence_bridge_installed` (up to 60 s; order read,
not run); the busy and power-cycle loop is written four times with three endings; the consent box twice, its
"kept" line testing in another order (`--no-backup` wins in B2, an existing backup in C2). The same fault
fw-liberator-34s removes from the harness.

Merge: C2 and the Espressif readout call `ota_push.deliver` in process (the script stays a thin command);
one `send_until_taken` holds the busy loop; one consent. Saves 120-200 lines. Risk: the highest here. C2 is
the first write on the most used route; the subprocess also carries the sign-in handover, `RECOVERY_LOCK` and
the event file; attended scenarios and the Espressif suite match some of its lines (E:3947
"serve_tasmota_ota.py"). Wants a real-cloud run as proof. Done when: no `output.tool_said` decides a send's
outcome; one busy loop; a test runs each outcome (not sent, busy, never fetched, part fetched, interrupted,
whole) through all four callers.

### M4. "eWeLink has the device back" is one rule

- `routes/arrival.py:305 online_in_ewelink`: the account's `online` flag alone; own loop; no `cloud_turn`.
- `routes/arrival.py:331 answering`: the flag and `ewelink_relay.answers`, in `cloud_turn`; used by
  `wait_for_sonoff`, `sonoff_answers`, `still_on_sonoff`, `readout_beken.py:353`.
- `report.py:869 wait_until_online`: the flag, a relay state in the record, and `answers`; own loop, 180 s.

`wait_for_sonoff`'s docstring says why `answers` is asked: "so not online still from before it left".
`online_in_ewelink` does not ask it, and all four callers call it straight after the person switched the
device off and on (`routes/helper_steps.py:123`, `readout_beken.py:241`, `readout_espressif.py:241`,
`routes/espressif/installer.py:256`), when the flag is most likely stale: a probable bug for people (U1), met
by no test, as every caller stops when unattended. Merge: one `arrival.until_answering(ctx, device_id, wait,
needs=...)` on `wait_until`; the three become calls. Saves about 35 lines. Risk: `online_in_ewelink` gets
stricter; check with the attended "busy" scenarios. Done when: one function decides it, and a test runs
stale-online, online-not-answering, unreachable and answering through every caller.

### M5. One MAC parser, and one "the account's record of this MAC"

Parsers that accept different things (run): `hostsys.normalise_mac` (pads `1:2:3:4:5:6`, takes 12 hex, passes
rubbish through: B2), `run_record.mac_sha256` (:151) and `report_data.device_hash` (:149) (strip every
non-hex character, refuse the unpadded form; two copies), `anonymise.mac_bytes` (:158), `records.MAC_RE`
(:48; refuses 12 hex, so `cli.py:633` refuses a `--device-mac` that `normalise_mac` would take). Five loops
compare `staMac`: `account.by_mac` (:52), `account.device_id` (:511), `report.py:207-216`,
`routes/espressif/identity.py:121`, `readout_device.py:87/120`. No bug beyond B2: inputs are normalised at the
edges, and a mismatch errs safe (`run_record.mismatch` :289 refuses a device's own record, never takes
another's). Merge: `hostsys.canonical_mac(text) -> str | None` (strict) under `normalise_mac`;
`account.record_by_mac(devices, mac)`. Saves about 35 lines. Risk low; the hashes must not change. Done when:
`staMac` is compared in one function, the hashes of the made-up MAC are unchanged, and tests cover 12 hex, no
MAC and an unsupported kind.

### M6. What a device runs, for this tool, is classified once

`detect.py:333 identify` (an address) and `detect.py:425 _ask_neighbours.ask` (the search) run the same probes
with separate tails, and `routes/source.py:41 find_current_firmware` has two tails again (the address given,
:46-100; the one chosen, :186-205) that each call `installer_left_by`, `esphome_safe_mode`, `adopt_device`,
`past_the_commit` and `part_way`. Differences (read): `startup`, `minimal` and the mover-by-update-port are
taken at any address given but only for a known MAC in the search (on purpose: the address is the person's
word); only the search says "untemplated", which `source.py:58-61` adds back for an address; `identify` asks
ESPHome before port 80, the search after. The mapping `mover/startup/hub -> midway` is written at
`unlock.py:388`, `source.py:55` and four places in `detect.py`; `restart.TASMOTA`/`OPENBEKEN`
(`restart.py:52-53`) copy `detect.LOCKED_AS`. No bug found. Merge in two steps: first the small one
(`detect.MIDWAY`, the `restart` sets from `LOCKED_AS`; about 10 lines, no risk); then one
`classify(host, known)` returning a `Found` and one tail in `source.py` (about 50 lines; risk medium, as the
search's refusals are deliberate). Done when: a table test runs every firmware by known/unknown MAC by port 80
open/shut through both ways in and each difference kept is named in the table.

### M7. "ESPHome is back on the Wi-Fi": one wait for I2 and K2

`routes/espressif/arrived.py:89 wait_for_esphome` (I2, ESP32 and ESP8266) has its own loop (:96-111), a copy
of `join.wait_for` (:625) with one more exit; `routes/beken/arrived.py:221 step_esphome_check` (K2) uses
`join.wait_for` and also waits for the relay to answer ("ESPHome's web server is up before its switch is",
:264-266). I2 goes straight on to the switches' settings without that test (U3). Merge:
`arrival.wait_for_esphome(ctx, wait, ready, not_taken=None)`. Saves about 30 lines; risk low. Done when: one
function holds the loop and the fall to the device's own network, and a test runs "answers", "moved address",
"own network up", "already on its network" and "never" through I2 and K2.

### M8. Sonoff's official firmware, "eWeLink's offer, else the public copy": one chain

`routes/espressif/sonoff_firmware.py:96 offered`, `:135 first_to_pass` (the ESP8266 reuses them,
`routes/esp8266/sonoff.py:1033-1067`) against `routes/beken/images.py:151-238, :384`, the chain written again.
Differs: "neither has it now" is `errors.Transient`, the step tried again, on Espressif and the ESP8266
(`espressif/sonoff.py:57`), but `NothingWritten`, not tried again, on Beken (`images.py:393`): an outage as
N4 or O2 needs the file stops a Beken run where the others try again. The cache key given to
`source.fetched_first` has three shapes. Merge: Beken onto `first_to_pass` with its own check. Saves about 40
lines; risk low. Done when: one function walks the sources, and a test runs "offered passes", "offered
refused, copy passes" and "neither reachable" through each family with the same class of stop.

### M9. The helper's shared steps are written once, and the ESP8266's backup names its chip as its installer check does

Near copies (read): `routes/esp8266/stock.py:24` and `routes/beken/stock.py:39 step_identify`;
`routes/esp8266/helper.py:301` and `routes/beken/helper.py:163 step_installer_check`;
`routes/espressif/helper.py:62 reach` against `routes/helper_steps.py:178`; `routes/espressif/helper.py:355
record_of` against `helper_steps.py:377` (one rule differs: no record place is `HelperError` in one,
`ValueError` in the other; harmless today, inferred). And `routes/esp8266/helper.py:541 keep_backup`
(:556-561) tells the chip's MAC as `chip_mac(host) or known`, where `installer_mac` (:129) has a second way
on the installer's own network; there the backup is filed under the MAC the run already has, unchecked, and
`source.refuse_another_than_named` can never refuse (covered in part by `check_installer_reached`; U5). Merge
each pair onto the shared one with the family's part passed in, and `keep_backup` onto `installer_mac`. Saves
about 75 lines; risk low. Done when: each pair is one function with hooks, and B4 on the installer's own
network files under the chip's MAC or refuses.

### M10. "Which firmware is this run for" has one answer

`runs.py:149 run_firmware` gives "tasmota" where none is recorded, whatever the family;
`routes/__init__.py:244 recorded_firmware` gives None until chosen and "tasmota" only for a 1.x run of a
family that has it (run: a Beken-or-any run from Tasmota stopped before A3 is "tasmota" to one, None to the
other); `report.py:182` is a third. No caller found where the default reaches a device (not traced through
every path: U6). Merge: `run_firmware` defers to `recorded_firmware`, the 1.x rule in one place. About 10
lines; risk medium (None reaching `FIRMWARES[...]`). Low priority.

### M11. Test tooling: the device checks ask FV whether a run converted, under one run budget

`tools/espressif/emulator/public_devices.py:77 run` has its own copy of the result pattern (FV.REPORT_RESULT),
needs exit 0 and "Converted" (never "Put back on", which `FV.converted` takes), and makes one run; B:3739
`way_checked` uses `FV.converted`, ignores the exit status and allows four runs with a power cycle between
(B:3779). So a no-fault conversion that needs a second run passes `check` on bekensim and fails it on QEMU; no
reason is written (U8). Merge: both ask `FV.run_result`/`FV.converted`; the number of runs is one rule with
its reason. Saves about 10 lines; risk low. Done when: that, and a test holds both checks to it.

### M12. Test tooling: the tool's lines the suites match are its constants

A check that fails when words are present goes quiet, with no failing test, when the tool rewords them.
Copied text today (each still matches; grepped): "That may have been the network - trying again" (E:4468),
"Settings reset to Tasmota's defaults" (E:511, 4509), "serve_tasmota_ota.py" (E:3947), "ESPHome's update
service did not answer" (E:4507), "Type PROCEED to go ahead" (E:4497), "It is a build of its own" (E:3876,
B:2386), "ESPHome in safe mode" (E:4501, B:2340), `UNNAMED_STOP` (B:2229), `INSTALLER_AGAIN` (B:645), "this
computer did not join" (E:4271), "cannot switch to" (E:4284), "The image is spoilt, as asked" (E:3552).
Merge: the tool names each (a constant, or an event) and the suites import it, as CONTRIBUTING asks of tests.
Risk none. Done when: no suite holds a copy of a line the tool prints, held by a test.

### M13. Test tooling: container names and state paths come from `emulator_instances`

`emulator_instances.PREFIX` (`tools/repo/emulator_instances.py:46`) is what claims and the core cap parse
names by; the names are written out again in about 25 places (E:1692, 2335; both `attended_engine.py`;
`tools/repo/home_assistant_check.py:477`; `tools/beken/emulator/helper_check.py:130`; B:835;
`tools/repo/prune_captures.py:193`; `state-{n}` in E:2428, 4824, `esp8266/check.py:168`,
`emulator_check.py:293, 726, 853, 977`). A rename in one leaves the cap counting containers it no longer
matches. Also `emulator_instances.docker_names` (:255-273) has its own Docker retry rule beside
`emulator_harness.docker_tried` (:132), outside fw-liberator-34s and -ajn. Merge:
`emulator_instances.name(family, n, role)` and `state(family, n)`; a test ties the shell scripts' names.
Done when: the literals are gone.

### M14. Test tooling: `backup_whole` is asked once, by family

E:4351 (a `flash.bin` exists and each is 4 MiB: no hash), B:2445 (each region's SHA-256 as the manifest
says), X:1187 (size and SHA-256 as its manifest says), for FAIL-BAD-BACKUP at diskfull. E's passes a 4 MiB
file of wrong bytes (read; none seen). Merge: `FV.backup_whole(records, family)` over the tool's own
manifests; the ESP32's size-only rule stays, said beside it, until B1's fix gives its backup a hash to hold
it to. Saves about 20 lines; risk none.

## 3. For phase C (fw-liberator-n4q.3): what the fault core should answer once

Already answered once, so the core only calls them: converted (`FV.run_result`, `FV.converted`), fired and
landed (`FV.untried`, `FV.not_fired`, `FP.Landing`), the brick verdict, unexpected, checks, names, screen,
run-again after a harness failure (`FV.judged_after_restarts`).

Answered twice or more, for the core to decide (all read):

- **C1. How many runs a person makes after a fault, and what is done between them.** E: `MAX_RUNS = 4` in
  all, set-up runs counted (E:275, 2557), `recover` is a switch and a 5 s sleep (E:4240). B: one run plus
  `RECOVERY_RUNS = 4` (six in apply: B4), `recover` waits until the device is ready, up to 300 s (B:1601);
  a third copy at B:3783. Own-build: E repeats `--replace-own-build` on its first further run only, B on
  none (U9). One loop and one budget; verdicts at the budget's edge will move.
- **C2. "Back on Sonoff's firmware and working".** E `firmware_now` (E:4130): the tool's `detect.identify`
  says "sonoff" (the LAN port open), waited 120 s. B `sonoff_works` (B:3156): switched off and on, then
  signed in at the stub and not answering as OpenBeken, within 300 s. B's is the stronger: a device that
  opens its LAN port but never signs in passes E. The core should take B's rule through the Engine; E's
  readout scenarios gain a power cycle and may show real failures.
- **C3. The order of the end-of-scenario verdicts.** E `finish` (E:4374) and B `judged` (B:2092, with
  B:2052-2075) share their parts but not their order: FAIL-CHECKS before BAD-NAME in E, after it in B;
  FAIL-SCREEN of any done run in E, only of a PASS in B. Only E: LEFTOVER (a firewall rule, helper or tool
  left running, E:4355), FAIL-ASKED-AGAIN, FAIL-RETRIED, FAIL-BACKUP-LINE, FAIL-IDENTITY. Only B:
  FAIL-NOT-LATEST on every conversion (E asks `release_of` only for `legacy`, E:4514), FAIL-SPOILT-FIRMWARE,
  FAIL-SETTINGS-LOST as suite hooks. Nothing says LEFTOVER and FAIL-ASKED-AGAIN should not apply on bekensim,
  nor FAIL-NOT-LATEST on QEMU: each is a check one suite silently lacks. One ordered list of (condition,
  verdict) with family hooks, and a unit test over every pair of problems.
- **C4. The watch at a fault's point: three, not two.** E `Scenario.watch` (E:2586) follows every point
  inside the emulator. B `Instance.in_emulator` (B:1048) does so only for the end-of-run check and settings
  points (B:2606-2611); every other point is followed from the host by `at_point` (B:1224, events polled each
  0.1 s), which B's own docstring says can land late (MISTIMED). fw-liberator-34s keeps the two in-emulator
  loops and does not touch `at_point`. The core should have one in-emulator watch for every point.
- **C5. Names for one finding.** Safe mode not waited out is FAIL-TAKEN-FOR-PART-WAY in E (E:4501) and
  FAIL-TAKEN-FOR-SONOFF in B (B:2346); B says MISTIMED where the first run found ESPHome itself (safe mode
  over), E has no such case and fails it. The fired notes are named apart: `FIRED_NOTE` E:2345
  ("ctrl_c_logged", "installer_given_wifi") against B:1678 ("ctrlc_seen", "wifi_given"), and B derives two
  from the runs' words afterwards where E notes them as it goes.

The pairs the epic lists by name, body against body:

| Pair | Same rule? | Where they differ |
| --- | --- | --- |
| `sid` E:1153, B:649, X:772 | yes, three copies | none |
| `scenarios()` E:1183, B:653, X:782 | generator alike | E yields, B and X return lists; B:657-676 and X:786-803 repeat the same loops; E takes "start" points and `CRITICAL_POINTS` per step, B and X fixed (10, 90) |
| `release_of` E:3666, B:2184, X:2139 | yes for ESPHome | when it is asked: C3 |
| `ports_open` E:3771, B:2290 | yes | timeout 2 s against 1.5 s |
| `esphome_now` E:3832, B:2349 | yes | none |
| `api_problems` E:4089, B:3055 | yes | E also keeps the server's output |
| `must` E:2858, B:1263; `not_applied` E:2854, B:1251; `signal` E:2869 / `signal_tool` B:1330 | yes | transport only; fw-liberator-34s touches `must` |
| safe mode: `go_safemode` E:3783 / `safe_mode_scenario` B:2302 | no | E makes a set-up run first; waits 2 s against 3 s + 5 s; names and MISTIMED: C5; E every route from ESPHome, B only to OpenBeken and Sonoff's |
| own build: `go_ownbuild` E:3841 / `own_build_scenario` B:2360 | nearly | set-up run only in E; own build starts within 180 s against 400 s (the chip's bootloader); "refused" read from the screen and log against the scenario log; the flag on further runs and the budget: C1 |
| bad image: `go_badimage` E:3523, E:4581 / `bad_image_scenario` B:2265, `sent_again` B:2250, X:215 | no | E fails (FAIL-NOT-SENT-AGAIN) unless the run itself sent again; B passes where any run up to the fifth sent again. Not fired: E by the tool's words (E:3550), B by the run's record (B:1700). Whether E's is the firmware's rule or drift is not written (U10) |
| readout: `go_readout` E:3881 / `readout_scenario` B:3169 | mostly | order: E FAIL-READOUT, FAIL-NOT-SONOFF, then handling; B handling first, so a hangup with no note and no whole readout is FAIL-READOUT in E and FAIL-NO-NOTE in B; "back on Sonoff's": C2; NO-INTERNET only in E (it alone runs on the real cloud) |
| converted readout: E:3939 / B:3325 | yes, other evidence | FAIL-SENT by the words "serve_tasmota_ota.py" in E (M12), by a `phase: serving` event in B |
| all readouts: E:3958 / B:3277 | yes | both `FV.readout_api_problems`; the switching between runs: C1, C2 |
| `backup_whole` E:4351, B:2445, X:1187 | no, three | M14 |
| `recover` E:4240 / B:1601 | no | C1 |
| the watches | no, three | C4 |
| the person: `attend` E:3156 / `Person` B:1901 | no | E reads every run since the scenario began and goes home by itself 5 s after the device's network goes; B reads the newest run's events only, goes home when told, and tries a join again each 15 s (U11). Switching is shared (`FV.Switching`) |
| the end: `finish` E:4374 / `judged` B:2092 | no | C3 |

## 4. Left apart, and why

The tool:
- `sonoff_without_backup` (`routes/espressif/__init__.py:24`, `routes/esp8266/__init__.py:333`): the ESP8266 counts on nothing it cannot read now; both say it is policy.
- May a step write over Sonoff's firmware with no backup (`routes/espressif/installer.py:986` against `routes/esp8266/helper.py:344-356`): a margin, said beside `NO_WAY_BACK`.
- `restarts_into_sonoff` three times, `installer_mac` three times: each chip's boot chain, and what each chip has to tell its MAC by.
- `write_record` (`routes/espressif/helper.py:270`) against `helper_steps.keep_record`: the ESP32's record shares a slot Sonoff's app may still be in.
- `identity.its_own` (ESP8266 only): an ESP32's record names no MAC to hold it to.
- `own_update.restarted_since`, `device.restarted_since`, Beken's `restarted_since_sent`: a blocked Tasmota falls minutes behind; OpenBeken has no boot count. Each says so.
- `StartedAgain`/`NotTaken` on K1-K3 only: only a Beken bootloader refuses an image at restart.
- `published_version`, `steps_for`, `DESTRUCTIVE_STEPS`, `RETRY_STEPS`, `STAGE_NAMES` per family: tables.
- `checked_app`, `flash_of`, `rebuilt_from`, `kept_backup`/`backup_copy`, `spoil_now` twice: image and flash formats.
- `device.Booted.wait_for_reboot`, `restart.until_restarted`, `back_after_going`, `until_gone`: one design already; the margins are reasoned beside the constants.
- `Device`/`Mover`/`Installer`/OpenBeken `boot()` and `reachable()`; `Device.reachable` against `Device.answers`: each firmware says another thing of its boot; said in the docstrings.
- The three backup savers (`records.py:394, 584, 655`): all refuse to replace a folder; a shared helper would save 15 lines on the path that must never overwrite. Leave.
- `readout_espressif`, `readout_esp8266`, `readout_beken`: one protocol, per-chip bodies; only the send is shared work (M3).
- Retry counts (`inching.TRIES`, `report.SWITCH_TRIES`, `openbeken.FLASH_TRIES`, `sonoff_kept.TRIES`, `helper_protocol.TRIES`, `wifi.WIFI_READ_TRIES`, `join.SETUP_SEND_ATTEMPTS`): different operations, each count reasoned.
- Interlock and inching per firmware: the firmwares' settings models differ.
- "Is this address my device": `account.device_at` (:339, strict), `readout.locate` (:530), `readout_device.device_at` (:137): a conversion must know its device, a readout sends by eWeLink id. Worth a comment in each naming the others.
- "Is the device on Sonoff's firmware": `arrival.sonoff_answers` (:342, certain: the LAN port, or eWeLink answering at its MAC), `wait_for_sonoff`'s inner rule (:433-468, also silent at its MAC on two looks with no installer) and `routes/beken/evidence.py:78` (silent at its MAC, two looks 5 s apart). The lenient two answer "may the step be marked done" and are followed by K3 or R2, which hold the device to the strict one. Worth a line in `evidence_installed` saying so.
- `runner.worth_another_go` (:310): the error's class, else its words; said there.
- `hold_to_its_device`'s "unsettled" (`routes/__init__.py:413`) against `settle_route`'s order (:446-468): the same three tests, equal today (read); too small for an issue. A shared `route_settled(state)` would keep them so.
- `join.wait_for`, `prompts.wait_for_host`, `device.answering_within`, `runner.answers_within`: different ends of a poll; little to save.

The test tooling:
- The three `helper_check.py`, the three `update_check.py`, the three `attended_engine.py`: shared where they can be (`helper_checks.py`, `esphome_updates.py`, `update_firmware.py`, `attended_bekensim.py`); QEMU's attended engine waits for phase B.
- Screen judging: one judge (`tools/repo/unattended_run.py:246`), held by `tests/repo/test_screen_judges.py`.
- `bricked` (E:4590, X:1018, B:3111), `spoilt_firmware`, `settings_lost`, `start_held`, `cut_of`, `window_of`: suite hooks, each chip's evidence.
- B's `inputs_problem`, `pull_in_problem`, `power_on_problem`, `params_in_app` and `esp8266/check.py`'s: thin wrappers over `emulator_check`'s classes.
- The handshake margin only on bekensim (B:2157, reason stated); NO-INTERNET, the cloud queue and OOM only in E (only E runs on the real cloud, under a memory cap).
- `RUN_LIMIT` 3600 (E) against 1500 (B, X): each engine's speed; one name, two values in the core.
- `fault_status.py:92` (`!= "PASS"`), `fault_compare.BRICKED`: a listing and a comparer's grouping, not verdict rules.
- `tools/beken/emulator/folders.py:90`'s own Docker calls: a standalone script, said there.

For fw-liberator-grb (waits not on its list): back on Sonoff's firmware 240 (`arrival.SONOFF_WAIT`), 300
(`readout_beken.SONOFF_WAIT`), 180 (`report.ONLINE_WAIT`), 330 (`ota_push.OFFLINE_WAIT`), the 10 s look
written four times; gone after a restart 30, 30, 60, 15 (`restart.GONE_WITHIN`, `arrival.GOES_WITHIN`,
`join.INSTALLER_GOES_WITHIN`, `join.SETUP_GONE_AFTER`); `STARTS_WITHIN` defined five times (90, 150, 180,
300, 300), each with its reason but for the bare `wait=180.0` at `routes/espressif/arrived.py:28` and
`routes/update.py:298`.

## 5. Unconfirmed

- U1. M4: `online_in_ewelink` returning True at once on a stale flag after a power cycle, so the firmware is
  sent to a device still starting. Needs the real cloud or the stub's timing.
- U2. M1: whether an address can go stale inside one run so that `gone_back` leads X3 to another device.
- U3. M7: whether I2 can reach the switches' settings before ESPHome's switches answer, as K2's relay test
  guards against.
- U4. M3: what C2 and the Espressif readout do on Ctrl-C (exit 1, then the evidence check, or "fetched
  none") against B2's immediate `KeyboardInterrupt`. Read, not run.
- U5. M9: whether a run reaches the ESP8266's B4 on the installer's own network with no `device_mac`.
- U6. M10: a path where `run_firmware`'s "tasmota" default reaches a device of a family without Tasmota.
- U7. M2: an order of runs on two computers in which `last_run` carries a readout's installer on as a
  conversion.
- U8. M11: why B's device check retries a conversion; no reason in the code, `docs/testing.md` or history.
- U9. C1: that E's and B's own-build scenarios fail on a further run without `--replace-own-build` (the flag
  is not kept in the run's record, `context.py:86`). Inferred.
- U10. Why E's bad-image rule demands one run and B's accepts several.
- U11. Whether B's Person, reading only the newest run, misses a join an earlier run still waits for (the
  `second` fault).
- U12. Whether anything but `legacy` catches an Espressif conversion ending on an older release of this
  project's firmware (C3).
- U13. Whether LEFTOVER's three looks could be made on bekensim's computer container as they are.

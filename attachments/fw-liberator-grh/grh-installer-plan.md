# grh addition: the ESP8266's route from the installer

Plan only: no code written, nothing run in an emulator. Read on branch
`esp8266-fault-suite` at 7bb556214. What is marked **to confirm** was read
from the code, not run.

## 1. What is wrong today

`routes/esp8266/__init__.py` has `SOURCES = ("sonoff", "tasmota", "esphome")`
and `steps_for` ends in `raise ValueError(f"no route from {source}")`.

A device left on the installer is already *found* as one: `detect` knows the
installer by its `/status` on every family, `source.find_current_firmware`
adopts it, and `routes.settle_route` records `source = "installer"`. Only
then does `apply_target` call the family's `steps_for`, which raises. So the
gap is the route, plus four things that become live once the route exists
(sections 3 to 5).

A second gap was found while reading, and decides three of the 17 cancel-new
scenarios (section 9, question 2): after W1, Tasmota (lite or the full
build) has no template until F4, so a fresh run finds it as `untemplated`,
which the ESP8266 has no route from either.

## 2. The route (reusing the steps there are)

No new step, no new plan maker, no new write sequence.

| From the installer to | Steps | Mirrors |
|---|---|---|
| Tasmota | `TASMOTA_FILES_STEP` (A5), `INSTALLER_STEPS` (N1, B4, L1), `TASMOTA_STEPS` (W1, W2, F4) | the route from Sonoff's, less `STOCK_STEPS` (B1, B2): Beken's `INSTALLER_STEPS + THROUGH_HELPER[...] + FINAL_STEPS` |
| ESPHome | `ESPHOME_FILES_STEP` (A5), `INSTALLER_STEPS`, `ESPHOME_STEPS` (I1, I2) | the same |
| Sonoff | B4, `SONOFF_FILES_STEP` (A5), `SONOFF_STEPS` (R1, R2) | Espressif's `START_STEPS + backup + [R1, R2]`: no L1, as Espressif's has no D5 |

`SOURCES` gains `"installer"`, with Beken's comment. In `steps_for` the
branch is three lines over the existing lists; to keep the families laid out
alike, name the per-firmware lists as Beken does (a `THROUGH_HELPER`-like
dict of `TASMOTA_STEPS` and `ESPHOME_STEPS`, and a files step per firmware)
so the `sonoff` and `installer` branches read the same but for `STOCK_STEPS`.

Why each step is in:

- **N1** finds the installer (its own network included), checks chip and
  sector 0, and writes this run's record on the device. Needed first: a
  fresh run knows only an address.
- **B4** is first on every route, to Sonoff too. It reads only. It is where
  the backup rule of section 4 is applied, and on the way to Sonoff it runs
  before A5 so that a device whose Sonoff firmware is still whole is backed
  up first, and A5 then finds a backup rather than asking eWeLink.
- **L1 must run again on the way to Tasmota or ESPHome.** W1 and I1 read
  L1's verdict from the run's state (`helper.BOOT`'s `plan`), which a fresh
  run does not have. L1 already finds where the installer is: at its high
  link it records `high`/`probed` and writes nothing; on a boot.bin the
  probe was not run on it records `option-a` and writes nothing; otherwise
  it does the moves again, each sending only what is not right yet.
- **To Sonoff no N1.** N1's `checked` refuses an installer under eboot,
  which is exactly where the way back leaves it. R1 reaches the installer
  itself and writes the record (`sonoff.reached` does on a way back; R1
  calls `helper.keep_record` first where the run began on the installer).

`RETRY_STEPS`, `DESTRUCTIVE_STEPS`, `OWN_NETWORK_STEPS`, `INSTALLER_SENDERS`,
`STAGE_NAMES` and `PLAIN_DESCRIPTION` need no new entry: every step is
listed already. `through_installer(firmware, "installer", esp8266)` becomes
true for all three, by `OWN_NETWORK_STEPS`.

## 3. How a device on the installer is recognised

**By this computer's record of the run** (the cancel-new and cancel-switch
case). `source.installer_left_by` sees this computer's latest run of the
device is an unfinished conversion and carries it on; the kind comes from
that run (`kind_left_part_way`). This works today, as the suite's
`sonoff>tasmota:W1:cancel-switch` showed by getting as far as "no route from
installer". Nothing to change.

**By the device's own record, with none on this computer.** N1 already
writes the record on an ESP8266 (`helper.keep_record`, in the tail at
0xF5000). But `source.installer_routes` picks the Beken helper or else the
Espressif one, and the Espressif `record_of` reads the MAC from `/efuse`,
which the ESP8266 installer does not serve (404): the record is always left
out. Fix, in its own commit as a found bug (section 8, commit 1):

- `installer_routes` picks by the family of the chip `/info` names (Beken,
  ESP8266, else Espressif).
- `routes/esp8266/helper.py` gains `record_of`, `record_on` and
  `restarts_into_sonoff`, the three names the other two families have.
  `record_of`'s body is Beken's but for where the MAC comes from, so the
  body moves to `helper_steps` and both call it. The ESP8266's MAC is the
  neighbour table's for the installer's address (as B4 files the backup,
  `chip_mac`); on the installer's own network, the SDK parameters' station
  MAC where its last three bytes are the chip id `/info` says; else none,
  and the record is left out, said.
- `restarts_into_sonoff` is "`/info` names a fallback slot": the installer
  names one only where boot.bin is in sector 0, the boot parameter names a
  user slot other than its own, and that slot holds a whole image that is
  not the installer (`work_out`, `layout_whole_ea` in `layout_esp8266.c`).

**With neither.** As on the other families: an installer that restarts into
Sonoff's firmware and was left by no run of this computer is restarted into
it (`installer_back`); one that does not is a conversion's, its kind asked
of the eWeLink account by its MAC, or the run stops, nothing written.

**At each point a run can stop** (Sonoff's firmware in user1; a `user2`
start is the mirror image, noted where it differs):

| Stopped | The device runs | Found as | Sonoff whole | On to Tasmota or ESPHome | To Sonoff |
|---|---|---|---|---|---|
| after B2, in N1 or B4 | the installer where Sonoff's updater put it, under boot.bin | installer | yes | N1, B4 (reads the backup), L1, on | restarted into it, nothing written |
| L1 by option A (boot.bin not probed) | the same, nothing written | installer | yes | L1 records `option-a` again | restarted into it |
| L1, a move begun or done | the installer in user1 or at its high link | installer | no | L1 again: `high` where it is there, else the moves again | question 1 |
| W1 or I1, before sector 0 | the installer at its high link, or in user2 by option A | installer | no | L1 records the plan; W1 or I1 writes what is not right yet. The other firmware is written from the same link (cancel-switch) | question 1 |
| W1 or I1, sector 0 erased to written | nothing | - | - | the brick window, as today (EXPECTED-BRICK) | - |
| W1 or I1, sector 0 written, not yet restarted | the installer, under eboot, not at 0x1000 | installer | no | N1 stops, nothing written: the firmware is written, switch off and on to start it | the same stop |
| W2 (direct or via lite), F4 before the template | Tasmota lite or full, no template | untemplated | - | question 2 | question 2 |
| L2 or X3, upload not taken | Tasmota or ESPHome as before | tasmota, esphome | - | today's routes | today's routes |
| L2 or X3, eboot copying | nothing | - | - | the brick window, as today | - |
| L2 or X3 taken; R1's writes under eboot | the installer at 0x1000 under eboot | installer | no | N1 stops, nothing written: finish the way back first (`--firmware sonoff`) | B4 (a backup here, or none taken), A5, R1 carries on, R2 |
| R1 in two stages, after its move | the installer in user2 under boot.bin | installer | no | L1 would move it; allowed, as from any installer | R1 carries on from user2 |
| R1, boot.bin and the parameter back, not yet restarted | the installer, Sonoff's firmware its fallback | installer | yes | as after B2 | restarted into it |

N1's `checked` says today, of any installer under eboot, "switch the device
off and on to go back to its Sonoff firmware". That is wrong in both eboot
rows above, so its refusal gets the two true sentences (by whether the
installer runs from 0x1000). Still nothing written.

## 4. The backup: where it must exist, and where it is refused

The rule to hold: **the device's Sonoff backup is only ever a read of a
flash whose Sonoff firmware is whole, and one kept is never written again.**

- `records.save_esp8266_backup` already never writes over a kept backup, and
  `installer.backup_not_needed` answers "existing" before anything is read.
  A fresh run on the computer that began the conversion therefore keeps the
  first backup untouched. Unchanged.
- **New guard in B4** (`helper.step_backup`). Today "written over already,
  no backup to take" is decided from this run's own state (L1 or W1 begun).
  A fresh run has no such state, so with no backup on this computer it would
  read a half-written flash and file it as the device's Sonoff backup. B4
  therefore also asks the device: with no backup here, one is read only
  where the installer says Sonoff's firmware is what starts next
  (`restarts_into_sonoff`); otherwise the outcome is "not taken", said on
  screen, as it is today within one run. One rule for every source.
- **Second check on the bytes** (`helper.keep_backup`): a flash whose boot
  parameter names no whole Sonoff image in a user slot is not kept
  (`sonoff.stock_slot` and `esp8266_image.ea_size`, as the way back and the
  readout's `sonoff_next` already test it). A backup the way back would
  refuse is not a backup. **To confirm** it changes nothing for a fault-free
  run from Sonoff's firmware and for a readout (the check's and the B4
  scenarios' backups must still be kept).
- **To Tasmota or ESPHome**, L1, W1 and I1 keep their own test
  (`backed_up_or_waived`): a backup kept, `--no-backup`, or "not taken".
  With Sonoff's firmware already written over and no backup here, the run
  goes on and says so, as Espressif's does: the device is on the installer
  and stopping helps nobody; the backup, if one was taken, is on the
  computer that began it (the device's record says whether one was, once
  section 3's `record_on` reads it).
- **To Sonoff**: where it is still whole, no backup is needed (R1 restarts
  into it, below). Otherwise A5 (`sonoff.step_files`) checks the backup on
  this computer, or what replaces it (eWeLink's offer and an identity),
  before R1 writes anything; R1 holds the backup to the chip and flash the
  installer says (`seal_refusal`), as now.
- `sonoff_without_backup(ctx, "installer")`, asked when Sonoff is chosen
  with no backup here, must answer for a device whose Sonoff firmware is
  whole ("its Sonoff firmware, still whole on the device") instead of
  refusing for want of an account record.

## 5. To Sonoff from the installer (R1)

R1 gains one thing at its top, for every source: **where the installer says
Sonoff's firmware starts next, restart into it, writing nothing**, as
Espressif's R1 does (`sonoff_by_restart`). Reuse `readout_esp8266.sonoff_next`
and `readout_device.back_on_sonoff`, which already check the slot is whole,
name it in the boot parameter if needed, restart, and wait; move
`sonoff_next` beside R1 in `routes/esp8266/sonoff.py` so both use one copy.
The run's record is written complete first.

This also closes a window in today's way back (**to confirm** with a test
before the change): R1 stopped between writing boot.bin back and its
restart leaves the installer in user1 under boot.bin, and R1 run again
refuses ("where it cannot write Sonoff's firmware back") until someone
switches the device off and on.

Under eboot (the way back's own installer) R1 is unchanged.

Under boot.bin with Sonoff's firmware written over (stopped in or after L1,
W1 or I1), R1 as built does not cover every layout: it refuses an installer
in user1, and has no move for an installer at its high link when Sonoff's
firmware belongs in user2. See question 1.

## 6. Safety rules, and why they hold

**The original backup is never lost.** Section 4: never written again; none
taken from a flash that is not whole, by the device's word and by the bytes.

**Sector 0 is written once per direction, by the plans that do it today.**
The route adds no write of sector 0. W1 and I1 write eboot last of all, R1
boot.bin last (or, in two stages, once with the move); each plan sends only
what is not right yet, so a step done again after sector 0 is whole does not
write it again, and a fresh run cannot reach W1, I1 or R1 except through the
same plan makers. A fresh run never guesses sector 0's state: L1, W1, I1 and
R1 each read `/info`'s `bootloader` and the link the installer runs from
before planning.

**The boot parameter's flag** is written only by `plans.esp8266_selecting`,
made from the parameters as read just before: the copy not live, whole, then
the flag, its first word last. A cut leaves the choice before or the one
after. Done twice it is the same safe sequence; the route adds no other.

**No new brick window**, so the suite's write table and its EXPECTED-BRICK
windows are unchanged. The one cost: on a boot.bin that fell back from the
probe, a fresh L1 probes again (and after W1's move to user2, moves back to
user1 first). Safe, slower; see risks.

## 7. Shared, and what is the ESP8266's own

Shared, used as they are: finding and adopting the device (`routes/source.py`),
`settle_route` and `choose_route`, `helper_steps` (reach, record, plans,
install), `installer.backup_not_needed`, `read_in_rounds`,
`stopped_without_backup`, `readout_device.back_on_sonoff`.

Newly shared: `record_of`'s body (Beken's and the ESP8266's) in
`helper_steps`; `installer_routes` choosing by family.

The ESP8266's own, and why:

- **L1 again.** boot.bin and a boot parameter, not a partition table, decide
  what starts, and where the installer runs decides what it can write. The
  other families' installer routes have no such step.
- **"Sonoff whole" is the installer's fallback slot**, not the record's
  `sonoff_whole` (Espressif) nor always-true (Beken): the ESP8266's record
  does not carry it, and the device can say it exactly.
- **No `/efuse`**, so the record's MAC comes from the network or the SDK
  parameters checked against the chip id.
- **An installer under eboot goes only to Sonoff**: eboot starts 0x1000 and
  reads no boot parameter, so none of L1's moves work there.

## 8. Commits, tests, proof, docs

**Commit 1 (found bug): an ESP8266 installer is asked as an ESP8266.**
`installer_routes` by family; `record_of`/`record_on`/`restarts_into_sonoff`
for the ESP8266; the shared `record_of` body. Tests: `test_source.py` (which
module each chip gets), `routes/esp8266/test_helper.py` (a planted record
read back; one of another device, another chip, a later format, a complete
one, each left out; `--new` and `--firmware` leave it out; fallback slot or
none), Beken's `record_of` tests unchanged and passing.

**Commit 2: the route from the installer.** Sections 2, 4 and 5. Unit tests,
each shown to fail on the commit before:

- `test_esp8266.py`: `steps_for` from the installer to each firmware is
  exactly the lists of section 2; `"installer"` in `SOURCES`; every step of
  those routes is in `STAGE_NAMES` and `PLAIN_DESCRIPTION`.
- `test_routes.py`: the ESP8266 joins
  `test_which_routes_run_the_installer_asked_alike_of_every_family` with
  `("installer", {"tasmota", "esphome", "sonoff"})`; `settle_route` on an S20
  found on the installer gives each firmware's route; `stage_layout` works.
- `test_helper.py`: B4 in a fresh run with no backup here and no fallback
  slot takes none and reads nothing; with a fallback slot it reads and
  keeps; with a backup here it is "existing" and the file's SHA-256 is the
  same after; `keep_backup` refuses a flash whose parameter names the
  installer or a broken image. L1 in a fresh run at the high link, in user1
  after a move, and on a boot.bin not probed.
- `test_tasmota.py`, `test_esphome.py`: W1 and I1 in a fresh run whose L1
  recorded each plan, over a flash part written; nothing written twice that
  is right.
- `test_sonoff.py`: R1 restarts where Sonoff's firmware is the fallback and
  writes nothing (the boot.bin-back-not-restarted case among them); under
  eboot from a fresh run it carries on; the layouts of question 1 as decided.
  N1's two refusals under eboot.
- `tests/repo/test_fault_verdicts.py`: the "from it" case no longer skipped
  for the ESP8266; `switch_offered` on the ESP8266's own tables is true at
  B2, L1, W1 (to Tasmota) and B2, L1, I1 (to ESPHome), false at W2 and F4.
- `tests/espressif/emulator/esp8266/test_fault_suite.py`:
  `test_a_cancel_switch_is_tried_only_while_the_device_runs_sonoffs_firmware`
  is rewritten for the new set, and no longer expects the `ValueError`.

**The suite's lists** (computed from the tables with the route patched in
memory, not run): 8 scenarios appear and none goes, all `cancel-switch`:
`sonoff>tasmota` L1 and W1, `sonoff>esphome` L1 and I1, `unprobed>tasmota`
L1 and W1, `unprobed>esphome` L1 and I1.

| List | Now | After |
|---|---|---|
| full | 713 | 721 |
| quick | 577 | 585 |
| gate | 642 | 650 |
| gate small | 84 | 84 (the same scenarios) |

cancel-new stays 17, cancel-switch goes from 2 to 10. Gate impact: the wide
gate list grows by 8, the small one not at all; and the cancel-new scenarios
that could never pass can, so the gate can go green on them. Nothing else in
`fault_gate` changes. The suite module needs only its comment at `OTHER`
changed: the scenarios follow from the routes' tables.

**What it makes passable.** Of the 17 cancel-new: L1 (4), W1 (2), I1 (2) and
R1 (2) need this route; L2 and X3 need it where the upload was taken before
Ctrl-C landed; B2 (2) never did. W2 (2) and F4 (1) do not pass by this route
(question 2). All 10 cancel-switch.

**Proof** (the prover's, on the test machines):

1. The 17 cancel-new and 10 cancel-switch, each PASS once, with its run's
   words: "Converting the device to ..." from the installer, B4 "backed up
   already", L1's plan.
2. Shown to fail when broken, on one scenario
   (`sonoff>tasmota:L1:cancel-new`, and `unprobed>tasmota:W1:cancel-switch`
   for the via-lite side): FAIL on the commit before (no route); FAIL with
   the route there but L1 left out of it (W1 stops, the installer not where
   the plan says), which shows the scenario tries the route's steps and not
   only that one exists; PASS as built.
3. Nothing lost elsewhere: the cancel-continue scenarios at the same steps,
   the B4 scenarios (`diskfull-once`, a power cut in B4), one write cut each
   at L1, W1 and R1, and the fault-free check both ways.
4. The backup: after each scenario of 1, the device's backup folder holds
   one flash, its SHA-256 the manifest's and the one the first run saved.
   The guard itself (no backup here, Sonoff written over) has no scenario in
   the suite, as every scenario's first run takes a backup before L1: it is
   proven by the unit tests, and its scenarios belong with fw-liberator-5aj
   (the starts with no backup on the computer); note it there.

**Docs**, in the same commits:

- `routes/esp8266/__init__.py`'s docstring and `SOURCES` comment; the
  comment at `OTHER` in the ESP8266 suite.
- `docs/testing.md`, "The ESP8266 fault suite": the cancel-switch sentence
  (no longer B2 alone, nor "no route from installer"), and "Still open".
- `docs/espressif-research.md`, by the ESP8266 power-cut table: section 3's
  table of where a stopped run leaves the device and how it is carried on.
- `devices/sonoff-s20/research.md`: what the proof showed, dated, under the
  fault suite's heading.
- `docs/what-happens.md`: only if it says which devices are carried on from
  the installer.
- `CHANGELOG.md`: one line with the S20's others ("in the emulator").
- `tools/repo/fault_coverage.py`: reasons that name the ESP8266's missing
  sources, where they change.

## 9. Risks and questions

**Risks.**

- B4's guard and `keep_backup`'s check touch every run's backup, not only
  the new route's. Hence proof step 3.
- A fresh L1 on a boot.bin that fell back from the probe probes again. If
  that proves slow or flaky, the previous run's `helper.BOOT` on this
  computer could be read instead; not planned, to keep one way.
- The record's `came_from` says "sonoff" for a run begun on a way back's
  installer, as nothing tells a fresh run what the device ran before. It
  affects words on another computer, not what is written. The builder may
  take it from this computer's last run of the device where there is one.
- "Sonoff whole" rests on `layout_whole_ea`, which reads the whole image
  and checks its CRC seal (read in the source). A unit test should still
  pin the case that matters: a `user2` start whose Sonoff image the high
  link writes over from the middle loses its fallback slot.
- Whether B2, L2 and X3 cancel-new pass today was not run.
- Seen, not fixed here: the runner's `backup_whole` reads Beken's manifest
  (`backup.json`); whether it judges an ESP8266's `diskfull-once` rightly
  should be looked at (for the main session to place).

**Questions for the maintainer.**

1. **To Sonoff from an installer that has written over Sonoff's firmware
   under boot.bin** (stopped in or after L1, W1 or I1). Covering it means
   making R1's layout rule general: where the installer's own image overlaps
   the slot Sonoff's firmware goes into, move to the other user link first,
   then write. That is new write sequences on four layouts, none of which
   the suite reaches today (cancel-new goes on to the same firmware), so
   they would need their own starts and write cuts. Recommendation: **refuse
   it for now**, nothing written, saying to go on to Tasmota or ESPHome and
   back from there; open a follow-up for the general rule with its cuts. The
   cost to a person: two more brick windows than the direct way would have.
   The restart where Sonoff's firmware is whole, and the way back's own
   installer, are built either way.
2. **W2 and F4 cancel-new need a second source, `untemplated`.** Without it
   3 of the 17 cancel-new still fail (`sonoff>tasmota` W2 and F4,
   `unprobed>tasmota` W2). Recommendation: **build it in grh as commit 3**:
   to Tasmota `TASMOTA_FILES_STEP`, W2, F4 (W2 already finds lite or the
   full build; F4 as ever), to Sonoff as from Tasmota (L2, R1, R2), to
   ESPHome `MOVE_NOT_BUILT`; `fault_coverage`'s `notemplate-generic` reason
   changes with it. One thing to settle there: F4 keeps the Sonoff identity
   in the old run's state across its reset, which a fresh run does not have;
   with a backup here it is read from that, with none it would be lost, so
   F4 should also look in this computer's last run of the device.
3. **Commit 1 inside grh?** It is a found bug the route depends on for a
   device with no record on this computer, which no suite scenario tries
   (carried on elsewhere is fw-liberator-yvi's). Recommendation: yes, in grh,
   unit-tested, its emulator scenarios left to yvi.

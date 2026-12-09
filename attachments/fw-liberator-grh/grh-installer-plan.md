# grh addition: the ESP8266's routes from the installer and from a Tasmota without its template

Plan only: no code written, nothing run in an emulator. Read on branch
`esp8266-fault-suite` at 7bb556214. Round 2: revised for the maintainer's
decisions of 2026-12-09 (the way back from a half-converted installer, the
`untemplated` route and the `installer_routes` fix are all built in grh).
What is marked **to confirm** was read from the code, not run. The list
counts were computed from the suite's own tables with the routes and
sequences below patched in memory.

## 1. What is wrong today

- `routes/esp8266` has `SOURCES = ("sonoff", "tasmota", "esphome")` and
  `steps_for` ends in `raise ValueError(f"no route from {source}")`. A device
  left on the installer is *found* as one (`detect`, `source`,
  `settle_route`), then has no route. The same for a Tasmota (lite or full)
  with no template yet, found as `untemplated`.
- `source.installer_routes` hands every installer that is not Beken's to the
  Espressif helper, whose `record_of` reads the MAC from `/efuse`, which the
  ESP8266 installer does not serve.
- **Found in this round, in R1.** Its one layout test is
  `under_eboot != (running == USER1) or running == stock`. Under boot.bin
  that lets through an installer at its high link (0xAD000) with Sonoff's
  firmware to go into user2 (0x81000 on): `restore_ranges` then leaves the
  installer's own image out of the middle of Sonoff's app, and
  `plans.esp8266_restore` only checks that the app's first sector is among
  the ranges. No route reaches R1 so today; the route from the installer
  would. The general rule of section 5 replaces the test.
- **Found, in the suite's runner.** `backup_whole` reads Beken's manifest
  (`regions`), which an ESP8266 backup's `backup.json` has none of: see
  section 8.

## 2. The routes (reusing the steps there are)

No new step. `SOURCES` gains `"installer"` and `"untemplated"`.

| From | To | Steps | Mirrors |
|---|---|---|---|
| the installer | Tasmota | A5 (`TASMOTA_FILES_STEP`), N1, B4, L1, W1, W2, F4 | the route from Sonoff's, less B1 and B2 |
| the installer | ESPHome | A5 (`ESPHOME_FILES_STEP`), N1, B4, L1, I1, I2 | the same |
| the installer | Sonoff | B4, A5 (`SONOFF_FILES_STEP`), R1, R2 | Espressif's from the installer: no N1, no L1 |
| untemplated | Tasmota | A5 (`TASMOTA_FILES_STEP`), W2, F4 | Espressif's `untemplated`, plus W2 for lite |
| untemplated | Sonoff | A5 (`SONOFF_FILES_STEP`), L2, R1, R2 | as from Tasmota (`HELPER_FROM["untemplated"]` is Tasmota's) |
| untemplated | ESPHome | `MOVE_NOT_BUILT` | as from Tasmota |

Why each step is in (unchanged from round 1 where not said):

- **N1** finds the installer, checks chip and sector 0, writes this run's
  record.
- **B4** first on every route from the installer; it only reads (section 4).
- **L1 again** on the way to Tasmota or ESPHome: W1 and I1 read L1's verdict
  from this run's state (`helper.BOOT`), which a fresh run has none of. L1
  finds where the installer is first, and writes only what is not right yet.
- **To Sonoff no N1**: R1 reaches the installer and keeps the record itself.
- **untemplated, W2 before F4**: W2 finds lite or the full build and sends
  lite the full one; A5 has fetched it. F4 as ever, but for section 6.
- `sonoff.firmware_to_hand` and `sonoff_without_backup` read Tasmota's Rule3
  for source `tasmota`; they do the same for `untemplated`.

`RETRY_STEPS`, `DESTRUCTIVE_STEPS`, `OWN_NETWORK_STEPS`, `INSTALLER_SENDERS`,
`STAGE_NAMES` and `PLAIN_DESCRIPTION` need no new entry.

## 3. How a device on the installer is recognised

Unchanged from round 1, confirmed in the code:

- **By this computer's record** (cancel-new, cancel-switch):
  `source.installer_left_by` returns before it asks the installer anything
  where this computer's latest run of the device is an unfinished
  conversion; the kind comes from that run (`kind_left_part_way`).
- **By the device's own record**: needs commit 2 (`installer_routes` by
  family; `record_of`, `record_on`, `restarts_into_sonoff` for the ESP8266;
  `record_of`'s body shared with Beken's in `helper_steps`). The MAC is the
  neighbour table's for the installer's address (`chip_mac`); on its own
  network, the SDK parameters' station MAC where its last three bytes are
  the chip id `/info` says; else none, and the record is left out, said.
  `restarts_into_sonoff` is "`/info` names a fallback slot".
- **With neither**: an installer that restarts into Sonoff's firmware is
  restarted into it (`installer_back`); one that does not is a conversion's,
  its kind asked of the eWeLink account by MAC, or the run stops.

What "`/info` names a fallback slot" means, read in `layout_esp8266.c`
(`work_out`): sector 0 is boot.bin, the live boot parameter names a slot
other than the installer's own, and that slot holds a whole `ea` image, CRC
checked, that is not the installer. So it is true only where Sonoff's
firmware is whole **and** already what starts next. The installer makes it
so each time it starts from a user link (`layout_startup`).

## 4. B4: the backup guard

The rule: **the device's Sonoff backup is only ever a read of a flash whose
Sonoff firmware is whole, and one kept is never written again.**

Today B4 decides "written over already, no backup to take" from this run's
own state (L1 or W1 begun). A run begun on the installer has no such state,
so with no backup here it would read a half-written flash and file it as
the device's Sonoff backup.

The guard, kept from round 1 and **narrowed to runs begun on the installer**
(`runs.run_source(ctx.state) == "installer"`), which is what keeps every
other run as it is:

- With no backup on this computer, B4 reads one only where the installer
  names a fallback slot. Otherwise the outcome is "not taken" (today's
  outcome and words within one run), nothing read.
- What is read is then checked before it is kept: the slot the installer
  named must hold a whole Sonoff image in the bytes read
  (`esp8266_image.ea_size`, not `sonoff.holds_installer`). Otherwise the
  outcome is "failed", as a read that will not come is: the run stops before
  anything is written.

Why it must be narrowed, and changes nothing elsewhere:

- **A fault-free run, and any run carried on by its own state**, has source
  `sonoff`: `step_backup` takes the path it takes today, byte for byte.
  Round 1 asked the installer in every run. That would have changed a run on
  a device whose boot parameter the installer cannot read or set (a version
  it does not know): it names no fallback there though Sonoff's firmware is
  whole, and the backup would have been skipped.
- **A readout** never runs `step_backup`; it calls `keep_backup` directly,
  before it puts the boot parameter right (`sonoff_next`). `keep_backup`
  itself is not changed: the bytes check is in B4's path only.
- `records.save_esp8266_backup` still never writes over a kept backup, and
  `installer.backup_not_needed` still answers "existing" before anything is
  read.

Unit tests hold both: a fresh run from Sonoff's firmware and a readout,
each with an installer that names no fallback slot, keep their backup as
today.

To Tasmota or ESPHome with Sonoff's firmware written over and no backup
here, the run goes on and says so ("not taken" passes
`backed_up_or_waived`), as Espressif's does.

## 5. Back to Sonoff from the installer (R1)

### What R1 reads, every time, before it plans

Nothing is taken from the run's state or assumed from the route.

- `/info`: `bootloader` (boot.bin or eboot), `running slot`, `own image`
  (start and end), `fallback slot`, `chip id`, `flash id`, the table's hash.
- Flash reads: the SDK's parameters (two copies and the flag sector), for
  the live boot parameter and what boot.bin starts by it
  (`esp8266_boot.chosen`).
- From what is written back (the backup, or what is put together without
  one): the slot Sonoff's firmware goes into, `S` (`sonoff.stock_slot`), its
  boot parameter and its sector 0.

The decision is one pure function of these (loader, running link, own
image, what the parameter starts, `S`), returning the stages to run. R1
runs them; the unit tests walk the function over every layout below.

### Rule 0: Sonoff's firmware whole and next to start

Where the installer names a fallback slot, R1 restarts it
(`installer.restart_into_sonoff`, as the readout and `installer_back` do)
and writes nothing but the run's record, complete. No backup is needed.

This is also the rule that **closes R1's own window** (kept from round 1,
now confirmed in the code): R1 stopped between writing boot.bin back and
its restart leaves the installer in user1 under boot.bin with the backup's
parameter naming Sonoff's slot; R1 run again refuses today ("where it
cannot write Sonoff's firmware back") until someone switches the device off
and on. With rule 0 it restarts. In two stages, stopped between boot.bin
and the restart into user2, the general rule below carries on (the move
finds every block right, and restarts). Rule 0 is a fix to today's way back
and is its own commit.

A5 on this route gets the same question first: where the installer names a
fallback slot, there is nothing to check ("its Sonoff firmware, still whole
on the device"), so a device with no backup and no account record is not
refused a restart. `sonoff_without_backup(ctx, "installer")` answers the
same.

### Under boot.bin, Sonoff's firmware written over (stopped in or after L1, W1 or I1)

One rule: **where the installer's own image overlaps the slot Sonoff's
firmware goes into, move to the other user link first; then write.**
"Overlaps" is `own image` against `[S, S + STOCK_SLOT)`; the other user link
is the user slot that is not `S`.

| Layout: installer at, Sonoff's into | Left by | Write sequence |
|---|---|---|
| user2, user1 | option A, W1 or I1 part written; L1 fell back then W1's move | restore into user1; boot parameter; restart. Today's second stage, unchanged |
| high, user1 | L1 done (probed), or W1 or I1 part written | restore into user1 from the high link (all but 0xAD000 to the record); boot parameter; restart |
| user1, user2 | Sonoff's firmware was in user2: L1's high link begun, or boot.bin fell back | restore into user2; boot parameter; restart. Today's one stage, less boot.bin |
| user1, user1 | L1's first move done, the high link not yet started | move to user2 (its link, the parameter naming it in normal mode, restart into it); then as user2, user1 |
| user2, user2 | Sonoff's firmware was in user2, option A: W1's move into user2 | move to user1; then as user1, user2 |
| high, user2 | Sonoff's firmware was in user2: L1 done | move to user1 from the high link; then as user1, user2 |

Reused as they are: `helper.move` (with `link_plan` and `link_start_plan`),
`helper.started_at`, `sonoff.restore_plan` and R1's `restore_ranges`,
`sonoff.selecting_plan`, `helper_steps.install`, `plans.Plan` and its
makers (`esp8266_link`, `esp8266_selecting`, `esp8266_restore`). No new plan
maker. A move never overlaps the link it is made from: the user links are
at most `LINK_MOST` long and the high link starts past user1's
(`images.checked`); a move into user2 is only ever made from user1. The
function refuses any other pair, nothing written.

**Sector 0 is not written under boot.bin.** It is the device's own boot.bin
already. With no backup, what is put together carries Espressif's boot.bin
1.7 in sector 0: under boot.bin it is left unwritten too, and the boot
parameter made live is the device's own live one set to user1 in normal
mode (`esp8266_boot.normal`, the form its own boot.bin reads, as the
readout's `sonoff_next` sets it), not the 1.7-form one `flash_of` builds.

### Under eboot

| Layout | Left by | Write sequence |
|---|---|---|
| installer at 0x1000 | the way back's own (L2 or X3 taken) | today's R1, one stage or two, unchanged |
| installer at user2 or the high link, eboot and the firmware written whole below it | W1 or I1 done to sector 0, the restart never made (stopped there, or the installer would not restart: `NOT_RESTARTED`) | with the backup: boot.bin back first (`boot_bin_plan`), then on as under boot.bin from that link, no restart between. Without: nothing written (below) |

boot.bin goes back first only where the live boot parameter, read now,
names the link the installer runs from: the installer pinned it there
before W1 or I1 wrote (`plat_before_write`), and the backup's boot.bin is
the one that started it there. After that one write boot.bin starts the
installer again, whatever is cut next.

### Which backup each needs, and what is refused

| Case | Needs | Without it |
|---|---|---|
| Rule 0 | nothing | - |
| Under boot.bin, any layout | the backup on this computer, held to the chip and flash the installer says (`kept_backup`, `stock_slot`, `seal_refusal`), all before the first write | put together as on the way back from Tasmota (`rebuilt_from`): the identity W1 or I1 kept in the firmware's settings, else Sonoff's factory store, else the eWeLink account's record; Sonoff's firmware as eWeLink offers it; A5 checks first. With neither: refused, nothing written, the device stays on the installer, and the words say it can still go on to Tasmota or ESPHome |
| Under eboot at 0x1000 | as today | as today |
| Under eboot at user2 or the high link | the backup on this computer: its sector 0 is the boot.bin that started that link | **refused**: no boot.bin is written. R1 restarts the installer, which starts the firmware already written whole, and stops saying to run again; the way back then goes from that firmware with no backup, as built (question 1) |
| A backup that fails its checks (not as its manifest says, another chip's seal, a parameter naming the installer) | - | refused, nothing written, as today |

### The brick windows

- **Under boot.bin: none**, on any layout, backup or not. Each move writes a
  link complete last, then the parameter by `esp8266_selecting` (the copy
  not live, whole, then the flag, its first word last). The restore writes
  Sonoff's app first sector last, then the parameter the same way. Before
  the first write over what is not its own, the installer pins its own link
  as the next start. A cut anywhere starts the installer again, or, once
  the parameter names it, Sonoff's firmware whole. Sector 0 is never
  written. The new write cuts hold this: every one must end on Sonoff's
  firmware, none EXPECTED-BRICK.
- **Under eboot at 0x1000**: today's two windows on the whole way back
  (eboot's copy at L2 or X3, boot.bin in R1). Unchanged.
- **Under eboot at user2 or the high link, with the backup: one window**,
  boot.bin over eboot, one sector, its first bytes last. It cannot be
  avoided: Sonoff's firmware needs boot.bin in sector 0. The alternative
  (restart into the written firmware and go back from it) costs two
  windows, one of them eboot's copy of a whole upload, so boot.bin first is
  the safer way wherever the backup has it.
- **No boot-flag write is new in kind**: every one goes through
  `esp8266_selecting`, made from the parameters read just before.

### N1's message under eboot

N1's `checked` says today of any installer under eboot "switch the device
off and on to go back to its Sonoff firmware". Wrong in both cases. Settled:

- **Installer at 0x1000** (the way back's own): "the device is part way back
  to its Sonoff firmware. Nothing has been written: run this again with
  `--firmware sonoff` to finish". No restart: it would start the installer
  again.
- **Installer at user2 or the high link** (the firmware is written, never
  restarted into): N1 asks the installer to restart, which writes nothing
  and starts that firmware, and stops: "the firmware written before was
  started: run this again". The run after finds Tasmota without its
  template (A5, W2, F4) or ESPHome. Where the run was going to the other
  firmware, the words say that needs Sonoff's firmware back first.

A readout's use of `checked` keeps one sentence of its own (it never meets
an installer under eboot that it sent).

## 6. F4 from a Tasmota without its template

F4 reads the Sonoff identity from Tasmota's Rule3 before its Reset 4, keeps
it in the run's state, and puts it back after. A fresh run begun after the
reset has neither. `kept_before_reset` therefore looks, in this order: Rule3;
this run's state; **this computer's last run of the device**
(`KEPT_IDENTITY` in its state, found as `source.kind_left_part_way` finds
the kind, the two sharing one walk over the runs); the backup. With none of
them and a read that answered, it goes on with none, as today.

## 7. Safety rules, and why they hold

- **The original backup is never lost.** Section 4.
- **Sector 0 is written once per direction**, by the plans that do it
  today, and by `boot_bin_plan` in the one new case. A step done again
  after sector 0 is whole does not write it again (the installer sends only
  what is not right yet).
- **The boot parameter** is written only by `plans.esp8266_selecting` and
  the installer's own pin.
- **Nothing is assumed of the layout**: L1, W1, I1 and R1 each read `/info`
  and the parameters before planning; R1's decision is a function of what
  was read, refusing any layout it does not list, nothing written.
- The one cost kept from round 1: on a boot.bin that fell back from the
  probe, a fresh L1 probes again. Safe, slower.

## 8. The suite's runner: `backup_whole` on the ESP8266

Read: `backup_whole` globs `*/sonoff-backup/backup.json` and reads
`["regions"]`. An ESP8266 backup's manifest is the same file name
(`ESP8266_MANIFEST = BEKEN_MANIFEST`) with `size` and `sha256` of
`flash.bin` and no `regions`, so it raises `KeyError` and answers False.
The runner calls its own function, not the suite's. So
`sonoff>tasmota:B4:diskfull-once` can only end FAIL-BAD-BACKUP on the
ESP8266, and a stale-record scenario would be judged with "no backup"
(**to confirm** in the first run; nothing says it was run yet).

Fix: the runner asks the suite (`suite_of(instance).backup_whole`), Beken's
its own as now; the ESP8266's holds `flash.bin` to the manifest's `size`
and `sha256`. Beken's and Espressif's verdicts do not change.

## 9. The fault suite

### Scenarios that follow from the routes alone

`fault_verdicts.switch_offered` reads the routes' tables, so 8 cancel-switch
scenarios appear and none goes: `sonoff>tasmota` L1 and W1, `sonoff>esphome`
L1 and I1, `unprobed>tasmota` L1 and W1, `unprobed>esphome` L1 and I1.
cancel-new stays 17; cancel-switch goes from 2 to 10. None appears at W2 or
F4 (no move between Tasmota and ESPHome) or on a way back.

### New saved starts: the installer where a stopped run leaves it

Made by `prep` as the Beken suite makes its `installer` start: a run of the
tool from a fresh test flash, its computer stopped at an event, the device
and its computer's captures (the backup, the run stopped) saved. Then, from
that device, one run to Sonoff with no fault, its journal kept and walked
against the write table, as every prep run's is.

| Start | From | Stopped at | Layout |
|---|---|---|---|
| `stopped-user1` | `sonoff`, to Tasmota | L1, as the high link's plan begins | boot.bin; user1, user1 |
| `stopped-high` | `sonoff`, to Tasmota | L1 done | boot.bin; high, user1 |
| `stopped2-user1` | `sonoff2`, to Tasmota | L1, the high link written, its parameter not yet | boot.bin; user1, user2 |
| `stopped2-high` | `sonoff2`, to Tasmota | L1 done | boot.bin; high, user2 |
| `stopped-user2` | `unprobed`, to Tasmota | W1, lite's body written | boot.bin; user2, user1 |
| `stopped2-user2` | `unprobed2`, to Tasmota | W1, after its move into user2 | boot.bin; user2, user2 |
| `written-high` | `sonoff`, to Tasmota | W1 done, its restart not made | eboot; high |
| `written-user2` | `unprobed`, to Tasmota | W1 done, its restart not made | eboot; user2 |

The two `written-` starts need the restart not to happen, which no stop from
outside can time (the restart follows its event within milliseconds). A
testing-only option, `--simulate-lost-restart STEP`, as
`--simulate-bad-image STEP` is: `helper_steps.restart_helper` at that step
sends nothing and goes on as after an answer lost. Its own commit
(question 2).

The two eboot layouts with Sonoff's firmware in user2 have no start: after
boot.bin they are `stopped2-high` and `stopped2-user2` exactly. The
decision function's unit tests cover them.

Each start's premise is held as the others' are (`start_held`): R1's result
says the layout it read and the stages it ran, and a run that went another
way is NOT-FIRED.

### New write sequences and cuts

Through the write table (`sequences`, `ROUTE_WRITES`), `prep`'s journal
walk and the cut generator (`writes`), as the others; the routes are
`CUT_ROUTES` (write cuts alone, at R1).

| Sequence | Route that cuts it | Cuts | Of them quick |
|---|---|---|---|
| `back-user2-from-user1`: user2's link and its parameter, under boot.bin | `stopped-user1>sonoff` | 8 | 4 |
| `back-sonoff-user1-from-high`: the pin, the restore, the parameter | `stopped-high>sonoff` | 11 | 6 |
| `back-sonoff-user2-from-user1`: the restore, the parameter, no boot.bin | `stopped2-user1>sonoff` | 8 | 4 |
| `back-user1-from-high`: the pin, user1's link, its parameter | `stopped2-high>sonoff` | 11 | 6 |
| `back-user1-from-user2`: user1's link, its parameter | `stopped2-user2>sonoff` | 8 | 4 |
| `back-boot-bin-from-high`: sector 0, the brick window | `written-high>sonoff` | 3 | 2 |
| `back-boot-bin-from-user2`: sector 0, the brick window | `written-user2>sonoff` | 3 | 2 |

52 cuts, 28 of them quick. `stopped-user2>sonoff` makes only
`back-sonoff-user1`, cut already on `tasmota>sonoff`: its prep run and walk
are its proof. The second halves of the other routes are sequences cut
already too. The six sector 0 cuts are in the `sector0` window
(EXPECTED-BRICK where the device cannot start); the other 46 must end on
Sonoff's firmware. Which pins and parameter copies each sequence really
writes is settled by the journals, as it was for the first table: the
counts may move by a few.

Four cuts after a commit (`AFTER_COMMIT`, which then reads `CUT_ROUTES`
too): the restart into user2 and into Sonoff's firmware on
`stopped-user1>sonoff`, the restart into user1 and into Sonoff's firmware on
`stopped2-high>sonoff`.

### The lists

| List | Now | Routes alone | With the starts and cuts |
|---|---|---|---|
| full | 713 | 721 | 777 |
| quick | 577 | 585 | 617 |
| gate | 642 | 650 | about 682 |
| gate small | 84 | 84 | about 86 |
| write cuts | 139 | 139 | 191 |

Emulator time, at the suite's average of about 10 minutes a scenario (the
earlier estimate: 700 scenarios, 120 emulator-hours): full about +11 hours
(to about 131), quick about +7, gate about +7, gate small under +1. The new
cuts start on the installer and run R1 alone, so likely less. `prep` gains
8 starts, each a part run from a fresh flash and a run back: about +2
emulator-hours for a whole prep. Beken's and Espressif's lists do not
change (held in the proof by comparing their `list` before and after).

## 10. Commits, tests, proof, docs

The branch's 14 commits are not pushed. So that history never says "no
route from installer" and then takes it back, commits 1 to 6 go in before
"The ESP8266 fault suite and its gate", and that commit and the two before
it take the fix-ups named below (a rewrite, with its backup branch, the
tree at the end compared with the tree built). Each commit passes the unit
suite on its own.

**Commit 1 (found bug): R1 restarts where Sonoff's firmware is whole and
next to start.** Rule 0, for the routes there are. Tests
(`test_sonoff.py`): boot.bin written back and not restarted, R1 again
restarts and writes nothing; the same in two stages carries on; a fallback
slot named while the bytes at it are not Sonoff's cannot happen by the
installer's word, so the failure path is the restart refused (the person
asked, or the run stopped unattended, as `restart_helper` has it). Shown
failing on the commit before.

**Commit 2 (found bug): an ESP8266 installer is asked as an ESP8266.**
Section 3. Tests: `test_source.py` (which module each chip gets; no chip
named, Espressif's); `routes/esp8266/test_helper.py` (a planted record read
back; one of another device, another chip, a later format, a complete one,
each left out; no MAC to be told, left out and said; fallback slot or none);
Beken's `record_of` tests unchanged.

**Commit 3: `--simulate-lost-restart STEP`.** Hidden, as the other
`--simulate-` options. Tests: at the step named nothing is sent and the
step ends as after an answer lost; at any other step the restart is sent.

**Commit 4: the ESP8266's route from the installer.** Sections 2, 4, 5
(rule 0 on A5, N1's messages) and R1's refusal of every layout it does not
write yet, by the decision function with only today's layouts allowed. Tests,
each shown to fail on the commit before:

- `test_esp8266.py`: `steps_for` from the installer is section 2's lists;
  `SOURCES`; every step named in `STAGE_NAMES` and `PLAIN_DESCRIPTION`.
- `test_routes.py`: the ESP8266 joins
  `test_which_routes_run_the_installer_asked_alike_of_every_family`;
  `settle_route` on an S20 found on the installer.
- `test_helper.py`, B4: begun on the installer with no backup here and no
  fallback slot, nothing read, "not taken"; with a fallback slot, read and
  kept; the slot named not a Sonoff image in the bytes read, "failed" and
  the run stops; with a backup here, "existing" and the file's SHA-256 the
  same after. Begun on Sonoff's firmware, and a readout, with an installer
  naming no fallback: kept as today. L1 in a fresh run at the high link, in
  user1 after a move, and on a boot.bin not probed. N1's two stops under
  eboot, the restart asked in one and not the other.
- `test_tasmota.py`, `test_esphome.py`: W1 and I1 in a fresh run whose L1
  recorded each plan, over a flash part written.
- `test_sonoff.py`: A5 and R1 with a fallback slot and no backup; under
  eboot from a fresh run R1 carries on; the high link with Sonoff's firmware
  to go into user2 is refused, nothing written (the bug of section 1).
- `tests/repo/test_fault_verdicts.py`: `switch_offered` on the ESP8266's
  tables.

**Commit 5: back to Sonoff from wherever a stopped run left the
installer.** The rest of section 5. Tests (`test_sonoff.py`):

- the decision function over all twelve layouts (six under boot.bin, the
  way back's two, and the four written and not restarted: user2 or the high
  link, Sonoff's firmware into user1 or user2), and every pair it must
  refuse;
- per layout, the plans run against a made-up flash: the ranges restored
  never touch the installer's own image, Sonoff's app is whole after, the
  parameter names it, sector 0 unwritten under boot.bin;
- each stage done again part way sends only what is not right yet;
- with no backup: the parameter in the device's own form, for a boot
  parameter of version 2 and of version 7; no sector 0 write;
- failure paths: no backup and no identity (refused, words true of an
  installer); a backup of another chip; under eboot away from 0x1000 with
  no backup (restarted, no write) and with a parameter naming another link
  (refused, no write); a move whose restart comes up at the wrong link
  (stopped, as `started_at` has it).

**Commit 6: the ESP8266's route from a Tasmota without its template.**
Sections 2 and 6. Tests: `steps_for` from `untemplated`; W2 from a fresh run
on lite and on the full build; F4's identity from the last run's state,
from the backup, and from neither with a read that failed (stopped before
the reset); `firmware_to_hand` and `sonoff_without_backup` for
`untemplated`; `test_routes.py` (`through_installer` false to Tasmota, true
to Sonoff).

**Fix-ups into unpushed commits** (no commit of their own):

- "Fault suites: the Beken runner takes a suite": `backup_whole` asked of
  the suite. Test: Beken's as now.
- "The ESP8266 fault suite and its gate": the ESP8266's `backup_whole`
  (tests: a whole backup, a spoilt `flash.bin`, no manifest, none taken);
  the comment at `OTHER`; its cancel-switch test written for the set of ten,
  with no `ValueError`.

**Commit 7: the ESP8266 fault suite cuts the way back from a stopped
conversion.** Section 9: the starts, `prep`'s stopped chains, the
sequences, `start_held`, `AFTER_COMMIT` over `CUT_ROUTES`, an instance
started on the installer, `tools/repo/fault_coverage.py`. Tests
(`test_fault_suite.py`): each new sequence's parts from the plan makers, no
address typed; `walk` passes a journal made from the table and names the
change in one with a write missing and one with a write too many;
`needed_starts` and `chain_routes` for a new route; `start_held` for each
start, a run that went another way NOT-FIRED; `prep` stops where a stopped
run's event never came, saying so; the lists' counts.

### Proof (the prover's, on the test machines)

1. Every cancel-new (17) and cancel-switch (10) scenario PASS once, with
   its run's words (carried on from the installer or the Tasmota without
   its template; B4 "backed up already"; L1's plan).
2. `prep` makes the eight starts, each run back to Sonoff's firmware with no
   fault holding the write table.
3. The 52 new write cuts and 4 after-commit cuts run: 46 and 4 PASS, the
   six in the window PASS or EXPECTED-BRICK, the report saying the window's
   size.
4. Shown to fail when broken, then PASS as built:
   - `sonoff>tasmota:L1:cancel-new`: on the commit before (no route), and
     with L1 left out of the route (W1 stops);
   - `sonoff>tasmota:W2:cancel-new`: without the `untemplated` route;
   - `stopped2-high>sonoff`, one cut of `back-user1-from-high`: with the
     overlap rule off (R1 restoring from the high link), the device does
     not end on Sonoff's firmware;
   - `sonoff>tasmota:B4:diskfull-once`: FAIL-BAD-BACKUP at 7bb556214, and
     again with one byte of the kept `flash.bin` changed before it is
     judged.
5. Nothing lost: Beken's and Espressif's `list` the same before and after;
   the fault-free check both ways; cancel-continue at the same steps; a
   power cut in B4; one earlier write cut each at L1, W1 and R1.
6. The backup: after each scenario of 1 and 3, the device's backup folder
   holds one flash, its SHA-256 the manifest's and the one the first run
   saved.

Not provable by a scenario, as every scenario's first run takes a backup
before L1: B4's guard, the way back with no backup from each layout, and
F4's look in the last run. Unit tests hold them; their scenarios belong
with fw-liberator-5aj (starts with no backup on the computer), to be noted
there.

### Docs, in the same commits

- `docs/espressif-research.md`, by the ESP8266 power-cut table: where a
  stopped run leaves the device (section 5's layout tables), what is read
  to tell, the rule, and the brick windows per layout.
- `devices/sonoff-s20/research.md`: what the proof showed, dated, under the
  fault suite's heading; the boot.bin-first way back and why.
- `docs/testing.md`, "The ESP8266 fault suite": the starts and how prep
  makes them, `--simulate-lost-restart`, the cancel-switch sentence (no
  longer B2 alone), the lists' counts, and "Still open (ESP8266)".
- `routes/esp8266/__init__.py` and `sonoff.py` docstrings, the `SOURCES`
  comment; the suite module's docstring and its comment at `OTHER`.
- `tools/repo/fault_coverage.py`: `notemplate-generic`'s reason (the
  ESP8266 has the source now; the scenario itself is fw-liberator-yvi's).
- `CHANGELOG.md`: one line with the S20's others.
- `docs/what-happens.md`: only if it says which devices are carried on from
  the installer.

## 11. Risks

- R1's rule is new on five layouts and none has been run. The cuts are the
  check; the builder should run `prep`'s eight chains before anything else.
- A start saved on the installer by option A (`stopped-user2`,
  `written-user2`) has no Wi-Fi sector in the installer's tail and Sonoff's
  settings are no longer readable to it, so it may come up on its own
  network. The suite's start of an instance on the installer must take
  that, as a scenario's person does.
- Tasmota lite taking the installer as its update at L2 (untemplated to
  Sonoff, stopped before W2's update) is not run yet: **to confirm** in the
  emulator; no suite scenario reaches it.
- A fresh L1 on a boot.bin that fell back from the probe probes again.
- Under boot.bin with no backup, Sonoff's firmware starts on the device's
  own boot.bin with a parameter set as the readout sets it; the SDK's other
  parameters are the installer's time's, as after any readout. Not run with
  what is put together.
- `esp8266_boot.chosen` reads only a version 7 parameter; on another
  version the written-not-restarted case is refused (restart, go back from
  the firmware), not written.
- A cancel that lands between W1's last write and its restart needs two
  runs after it, not one (N1 restarts and stops; the next run finishes).
  Within the scenarios' allowance of runs.
- The record's `came_from` says "sonoff" for a run begun on a way back's
  installer; words on another computer only.
- The counts in section 9 move by a few once the journals say which pins
  and parameter copies are written.

## 12. Questions for the maintainer

1. **Written and never restarted (eboot in sector 0, the installer at user2
   or its high link), with no backup on this computer.** Recommendation, as
   planned: write nothing, restart into the firmware already written, and
   go back from it without a backup, as built (two brick windows). The
   other way would write Espressif's boot.bin 1.7 under an installer at a
   link that boot.bin was never seen to start, which could leave nothing
   that starts.
2. **`--simulate-lost-restart STEP`, a seventh hidden testing option in the
   tool.** Recommendation: yes. It is the only way found to make the two
   `written-` starts every time; without it their six sector 0 cuts cannot
   be armed, and that layout would rest on unit tests alone.

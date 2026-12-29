# Plan for fw-liberator-28e: each conversion carries the settings the device has now

Planned against main at 9a18bbd08 (begun at 683eb2060; the work that landed
between is in [Risks](#risks)). Nothing here is built: the prototype named in
[Tried](#tried-in-the-emulator) was two uncommitted patches, kept beside this
page. Each finding says how it is known: **tried** (run in the emulator for
this plan), **read** (in the code or the pages), or **inferred**.

## The fault, as the code has it

- `routes/espressif/installer.backup_not_needed` (C3, and the ESP8266's B4,
  which calls it) and `routes/beken/arrived._back_up` (B4) read nothing where
  `records.find_backup` finds a backup, or `--no-backup` is given (read).
- Every setting a conversion carries from Sonoff's firmware is then read from
  that backup through one function, `motor.read_backup(ctx, read)`: four
  callers in `inching.py` (one for each way a firmware keeps inching; the
  ESP8266's finds interlock in the same record) and `motor.backup_settings`
  (read).
- So does a run with `--no-backup`, or one whose backup failed and was waived:
  it has no backup, so inching and interlock are said not to be read, and a
  Dual R3 in motor mode is converted as two relays with nothing said
  (`motor.sonoff_motor(None)` is None, so `drives` is False) (read).
- Tried on the S20: see [Tried](#tried-in-the-emulator).

## What is read from the backup

For use on the new firmware or on the way back, on each chip. "Can change"
means after the first backup, by the owner or by Sonoff's firmware.

| What | Read by | Chips | Can change | If stale | In this issue |
|---|---|---|---|---|---|
| Inching, each relay | `inching.in_backup` (F4, I2, K1, K2) | all | yes, in the app | a time the owner took off is given, or a new one is not; nothing says so | **yes** |
| A TH's auto mode (`autoEnable`), beside inching | `inching.in_settings` | ESP32 | yes | a relay is given "comes on by itself" with no thermostat left to turn it off, or is refused it | **yes**, same record |
| Interlock | `interlock.in_backup` | ESP8266 four-channel builds | yes | two relays that drive a motor can be on together | **yes** |
| Motor mode (`deviceMode`) | `motor.drives`: which ESPHome is written (I1), Tasmota's shutter (F4), the device's record of the run, the end check | Dual R3 | yes, the app's work mode | a device now driving a motor is given two free relays | **yes**, the worst of them |
| A motor's travel, direction, wall switches | `motor.motor_setup` | Dual R3 | yes: calibrated again, switches changed | wrong travel or direction | **yes** |
| Wi-Fi name and password | `wifi.wifi_the_installer_joined` (S1, I1), `routes/esp8266/helper.kept_wifi` (L1, W1, I1), `wifi.wifi_from_backup` (a move from ESPHome, held to the name ESPHome is on) | ESP32, ESP8266 | yes: new router or password, device paired again | the next firmware cannot join; it raises its own network and the tool asks. Loud and recoverable, but the run says "those the installer joined with", which they are not | no: its own issue (question 5) |
| Meter calibration | `wifi.backup_calibration` (F4, I2) | ESP32 | not known to: a factory value | - | no: the original is right |
| Sonoff identity (id, key, model) | `identity.from_backup`, first in `identity_for_helper` on both chips; R1 | ESP32, ESP8266 | not known to: written at the factory | - | no: **goes on using the original** |
| MAC | the folder's name, from the chip | all | no | - | no |
| Partition table, bootloader hash | `installer.require_known_layout`, `evidence.backup_bootloader_sha256` | ESP32 | no: an update writes neither | - | no |
| Sonoff's firmware and all its settings, for the way back | `plans.back_to_sonoff` (R1), `routes/esp8266/sonoff.kept_backup`, `routes/beken/images.backup_copy` | all | yes | the device goes back as it was when backed up: an older Sonoff version, the settings and the Wi-Fi of then | no: **the way back goes on using the original** (below) |
| The form an ESP8266's settings are kept in, checked only as a backup is read (`helper.other_form`) | B4 | ESP8266 | not known: by a Sonoff update | a device in the other form is converted unchecked | no: its own issue (question 6) |
| Sonoff version, date (`device.json`) | menus, the warning before PROCEED | all | yes | says the version of then; the run itself asks eWeLink | no |

Not read from the backup at all, so not stale: a Beken device's Wi-Fi and
calibration (each firmware reads the device's own store), a move's inching and
motor setup (asked of the firmware the device runs, `note_running`), a relay's
power-on state (not carried from Sonoff's firmware by any route).

**The way back.** A converted device holds no Sonoff settings, so there is
nothing newer to read: the backup is the only whole copy, and going back
writes it as it is. That is right, and the pages should say what it means: the
device returns as it was when the backup was taken, a Wi-Fi changed since
included. From the installer, before anything is written over, the way back is
a restart, and the device keeps its settings of now (`NOT_HELD_TO_THE_BACKUP`
already says why: Sonoff's firmware writes its settings as it runs) (read).

**The identity.** `identity_for_helper` takes the backup's first on both chips.
Nothing read shows the id, key or model changing after the factory, and the
fresh read below never holds them (it keeps no secret), so it stays as it is.

## The source of the current settings

Compared for a conversion from Sonoff's firmware:

| Source | Right? | Time | Fails how | Code |
|---|---|---|---|---|
| **The installer reads only the sectors that hold them** (chosen) | yes: the flash the firmware itself would start from | under 5 s (below) | as any read through the installer, which the next step needs anyway | one shared reader; the parsers there are, unchanged |
| The whole flash read again | yes | a minute or more, each run | the same | none new, but a second "backup" to keep apart from the original |
| OpenBeken's read (`/api/flash`) once it runs | yes on a Beken device, whose store no firmware writes | seconds | not there on the way to ESPHome, nor on an ESP | a second path for one family and one firmware |
| eWeLink's record (`pulses`, `pulse`, `pulseWidth`, `lock`, `workMode`) | what the device last reported, not what its flash holds; a motor's travel not looked for there | none | device offline, record behind, nothing on a run begun at the installer | a second reader for each firmware's wording, and a stub to match |
| The LAN | the tool no longer fetches a device's key | - | - | not considered further |

The sectors, each read through `Helper.read_checked` (each range against the
device's own SHA-256 of it):

| Chip | What | Where | Size |
|---|---|---|---|
| ESP32 | the partition table's sector and the `nvs` partition | `Layout.sonoff_table_at`, `Layout.nvs` | 68 KiB; 260 KiB on the TH Elite's layout |
| ESP8266 | the relay record's two sectors and their index | `esp8266_settings.SECTORS[0]` to `END` | 12 KiB |
| Beken | the app store | `ef40.APP_STORE` | 44 KiB |

- **Time**: an emulated ESP32-C3 gave its 4 MB in 22 s (read, in a kept
  run's log), and the tool's own line says about a minute on a device, so
  68 KiB is about 1 s and 260 KiB about 4 s (inferred). The emulated S20's
  12 KiB: see [Tried](#tried-in-the-emulator).
- **Possible before they are written over** (read): the read is in the backup
  step, C3 or B4, which every route from Sonoff's firmware and from the
  installer has, before D5, S1 and I1 (ESP32), L1, W1 and I1 (ESP8266), N2 and
  N3 (Beken). A Beken device's store is never written.
- **Torn?** No: the installer runs then, not Sonoff's firmware, so nothing
  writes meanwhile (read). A save Sonoff's firmware had begun as it restarted
  into the installer is read as that firmware would find it at its next start,
  which is what each reader was built and tried for
  (`esp8266_settings.newest`, with the power cut at each write; NVS and
  EasyFlash by their own design).

## The design

1. **One module, `tools/autoflash/sonoff_kept.py`**: what Sonoff's firmware
   keeps of the settings a conversion carries. `of_flash(kind, flash)` gives
   them as small records, by what the kind has: an ESP8266's relay record, an
   ESP32's `pulse...`, `autoEnable`, `deviceMode` and motor settings, the ais
   SDK's outlets record, a Beken's `outlet&conf`. Each is what today's five
   readers already take out of the flash, kept as JSON, bytes as hex,
   dictionaries cut down to the keys named: no Wi-Fi, no key, no id.
2. **`sonoff_kept.read(ctx, reach)`** reads the kind's sectors
   (`sonoff_kept.spans`) through the installer into an image blank elsewhere,
   calls `of_flash` on it in memory, and keeps only the records, in the run's
   inputs (`sonoff_kept.KEPT`). No file is written and nothing is filed in the
   device's folder, so nothing can be taken for the backup, and nothing secret
   outlives the read. The run's inputs outlast a run stopped and carried on,
   which a file with the Wi-Fi password in it could not: `cmd_run` deletes a
   run's secret files however it ends.
3. **Each family's backup step calls it** (C3, the ESP8266's B4, the Beken
   B4 through the installer) where all of these hold: the run goes to another
   firmware than Sonoff's; the kind has something to carry (`Kind.inching` or
   `Kind.motor_mode`); the backup was not saved by this run (then it is
   current, and nothing more is read); and Sonoff's settings are whole on the
   device, by the test the step already makes before it would keep a backup
   (below).
4. **One reader for every consumer, `sonoff_kept.found(ctx)`**, in place of
   `motor.read_backup`: the run's fresh records; else the records of the
   backup. `sonoff_kept.source(ctx)` says which: `DEVICE`, `BACKUP` (this run
   saved it) or `EARLIER` (a backup from before, the device not read).
5. **A read that fails is tried again, then stops the run** before anything is
   written over, on every chip (`errors.CutOff`). No run goes on with an
   earlier backup because a read failed.
6. **`EARLIER` is left for one case**: the device no longer holds Sonoff's
   settings (a run begun anew part way, after they were written over). Then
   the backup's are used as today and the end of the run says they are the
   backup's, with its date. It is reported and counted.
7. **A motor's mode found on the device is remembered** in `device.json`, so a
   later move does not "put right" from an older backup what the owner
   changed (below).
8. **No new line on the screen** where the read goes well: one line in the
   log. `--no-backup` keeps no backup and now carries the settings all the
   same.
9. **The first backup is never opened for writing**: the change adds reads of
   it only.
10. **Each family's standing check** reads out, changes the setting, converts,
    and must find the new one; the backup's files must hash as before.

### Whole on the device

The read is made only where the step would also take a read of the flash for
a whole backup, each family by what it has already:

- **ESP32**: none of `installer.AFTER_BACKUP` begun in this run; the device's
  record does not say Sonoff's firmware is written over
  (`helper.sonoff_whole_by`, read through the installer at `record_at`, the
  test `sonoff_whole_in` makes on a backup's bytes: one function for both);
  and the device came from Sonoff's firmware (`helper.came_from`).
- **ESP8266**: none of its `AFTER_BACKUP` begun; the installer names a
  fallback (`helper_protocol.fallback_address`), as `back_up_from_installer`
  asks.
- **Beken**: always. No step writes its store.

Why not wider: an NVS partition half written over by S1 still parses, and
older entries in pages not yet erased could be read as current (inferred). A
run begun anew between D5 and S1 is therefore `EARLIER`, though its settings
are intact: rare, said, and counted.

### A motor's mode on a later move

`motor.drives` takes a backup that says "motor" as enough on any route, so
that a device an earlier release converted to two relays is put right. Once a
conversion goes by the device and not the backup, that turns on its owner: a
Dual R3 backed up in motor mode, set to relays in the app, converted to
relays, would be made a cover by its next move. So a run that reads the mode
off the device (or with its own backup) writes it to `device.json`
(`records.remember_device(mac, sonoff_motor=...)`), and `drives` asks that
before the backup. A device with no such line is judged as today.

## Steps

Each is one commit that passes alone: `python3 tests/run.py`, the lint of what
changed, and the website's tests where it is touched. Docs go with the change
that makes them stale.

### 1. Sonoff's settings a conversion carries, read by one function

No behaviour changes.

- New `tools/autoflash/sonoff_kept.py`: `of_flash`, `found` (the backup's,
  for now) and the reading of the backup's file moved from
  `motor.read_backup`, which goes.
- `inching.esp8266_kept`, `inching.in_backup` and `motor.backup_settings` ask
  `sonoff_kept.found`; the readers they passed (`inching.sonoff_settings`,
  `outlets_record`, `outlet_settings.kept`, `esp8266_settings.newest`,
  `motor.sonoff_settings`) are called by `of_flash`. The log's lines ("Sonoff's
  relay settings in the backup: ...") stay where they are.
- `tools/espressif/emulator/fault_suite.py` reads `motor.sonoff_settings` on a
  backup directly: unchanged.
- Tests, `tests/autoflash/test_sonoff_kept.py`: each kind's records from a
  flash built by the tests' own builders (as `test_inching.py` and
  `test_motor.py` build them); a flash cut short, one with no NVS partition,
  JSON that does not parse, a store with no `outlet&conf`: None for that
  record alone; no backup: None; the records hold none of the fixture's Wi-Fi
  password, key or id (searched for as bytes in the JSON). `test_inching.py`,
  `test_interlock.py`, `test_motor.py` pass with only their patching of
  `read_backup` moved.
- Emulator: one standing check for each family (`emulator_check.py
  sonoff-s20`, an ESP32 kind with inching, `sonoff-s61`), each to pass as
  before.
- `Changelog: none`.

### 2. A conversion carries inching, interlock and a motor's setup as the device has them now

- `sonoff_kept`: `spans(kind)` (the table above, from `layouts`,
  `esp8266_settings` and `ef40`, a comment beside each family's saying why
  those sectors); `read(ctx, reach)`; `KEPT`; `source`; `found` taking the
  run's records first; `TRIES` and the stop's words.
- `routes/espressif/installer.step_backup`: after `require_known_layout`, where
  the outcome is not `saved` and the settings are whole, `sonoff_kept.read`,
  then `keep_record`, so the device's record has the motor's setup of now.
  `sonoff_whole_in` split so that the record's two sectors can come from a
  backup's bytes or from the installer.
- `routes/esp8266/helper.step_backup` and `routes/beken/helper.step_backup`:
  the same call, each with its own test of "whole". Not
  `routes/beken/arrived.step_backup`, a move's, which carries nothing of
  Sonoff's: a comment says so.
- `inching.set_up`, `interlock.in_backup`, `motor.drives`, `motor_setup`,
  `timed`, `log_sonoff_motor`: unchanged but for the wording below; they see
  the fresh records through `found`.
- `records.remember_device(mac, sonoff_motor=...)` and `motor.drives` asking
  it first.
- `runner` (where `left_to_say` is gathered): one more line where
  `sonoff_kept.source` is `EARLIER` and something was said.
- `failures.py`: the stop classed `device-lost`.
- Pages, in this commit: `docs/what-happens.md` (both step 7s, "A device
  backed up before is not read again"; Inching and Interlock, "from your
  device's Sonoff backup"; a sentence under Going back that the device returns
  as it was when backed up); `docs/technical-details.md` ("rather than reading
  the device again"; `--no-backup`); `devices/sonoff-dualr3/README.md` and
  `motor.py`'s, `inching.py`'s and `interlock.py`'s docstrings, which say the
  backup holds it; `docs/espressif-research.md` and `docs/beken-research.md`,
  under each setting's place, that a conversion reads those sectors and how
  long it took; `CHANGELOG.md`.
- Unit tests, each failing without the change:
  - `test_sonoff_kept.py`: `read` builds the image from exactly `spans` (a
    fake installer that refuses any other range); a range that arrives other
    than its hash is read again; the installer gone for every try: `CutOff`,
    with the stop's words by their name, `reach` called again between tries,
    nothing kept; `found` gives the fresh records over a backup that differs;
    a state file written and opened again gives them still; the state file
    holds none of the fixture's secrets; `source` in each of its three cases.
  - `tests/autoflash/routes/espressif/test_installer.py`,
    `routes/esp8266/test_helper.py`, `routes/beken/test_helper.py`: by outcome,
    one table for all three: `saved` reads nothing more; `existing`, `not
    wanted`, a waived `failed`, `unreadable` read; a run to Sonoff's firmware
    reads nothing; a kind with nothing to carry reads nothing and reaches no
    installer for it; a step of `AFTER_BACKUP` begun reads nothing; not whole
    (each family's own sign) reads nothing and leaves `EARLIER`; the backup's
    folder hashes the same before and after, and its files are still
    read-only.
  - `test_inching.py`, `test_interlock.py`, `test_motor.py`: a backup with one
    setting and fresh records with another: the fresh one is given; a Dual R3
    whose backup says relays and whose device says motor gets the motor's
    ESPHome (`images.esphome_image`) and the reverse; `--no-backup` with
    fresh records carries them; `EARLIER` adds its line and gives what the
    backup has; `drives` on a move with `sonoff_motor` False in `device.json`
    and a backup saying motor: False.
  - `test_failures.py`, `test_runner.py`, `tests/autoflash/end_screens`: the
    stop's class, the extra line once, the stop's screen.
- Emulator proofs, by hand on this commit, each kept (the standing check
  comes in step 4; until then the check is edited locally as the prototype's
  `check.patch` does, not committed):
  - S20 (inching) and 4CH R3 with `--interlock`: read out, setting changed,
    to Tasmota and to ESPHome: the new one, on the pins.
  - An ESP32 kind with inching, and the Dual R3 from relay mode to motor mode
    after its backup: the cover's ESPHome and Tasmota's shutter.
  - S61: the same to OpenBeken and to ESPHome.
  - On each: the SHA-256 of every file under `sonoff-backup/` before and
    after.

### 3. Reports: where a run read Sonoff's settings from

As 292ad78ec did for inching, the same files:

- `report_data.py`: `settings_read`, one of `sonoff_kept.SOURCES` or null (a
  move, a kind with nothing to carry, a run that stopped before).
- `tools/repo/report_schema.py`, `website/api/report-schema.json`,
  `website/api/reports.js`, the one pending migration
  `website/api/migrations/0007_reports_of_4_0_0.sql` (a column, never a new
  file), `website/api/alerts.js`: the nightly email counts people's runs of
  the day before that were `earlier backup`, by device, in one line, as
  `inchingUnreadLines` does.
- `docs/what-the-tool-sends.md`, `website/README.md`, `CHANGELOG.md`.
- Tests: `test_report_data.py` (each source, and none), `test_report_schema.py`,
  `website/test/alerts.test.mjs`, `database.test.mjs`, the fixtures' refused
  values (a word no run gives, a boolean, a date).

### 4. Emulator check: a setting changed after a readout is the one carried

As 2e59cecbb, on every family:

- `tools/beken/emulator/fault_suite.py` `check_way` (the ESP8266's and the
  Beken's): a way that begins with a readout sets one time before it
  (`emulator_check.BEFORE_READOUT`, new) and the check's own after it; the
  firmware after must have the second; back on Sonoff's firmware from another
  firmware it must report the first, the backup's. With `--interlock`: none
  before, on after. The Beken `CONVERTED_WAYS` gain `sonoff>readout` at the
  head of one way; the ESP8266's first way has it.
- `tools/repo/emulator_check.py` `check_public_dump` (ESP32): one way reads
  out first (`readout`, unattended, as the fault suite's `go_readout` runs
  it), then sets the time, then converts; with `--motor`, the copy is read out
  in relay mode, set to its motor's settings, then converted.
- Each way that had a backup before its conversion ends with `backup_same`:
  the SHA-256 of each file under the emulated computer's `sonoff-backup/`,
  taken after the readout and again at the way's end.
- `tools/espressif/emulator/esp8266/README.md` ("That is before the readout,
  as a conversion uses the backup a readout took, and reads none again"),
  `docs/emulator.md` ("has some set there before its conversion"),
  `docs/testing.md`.
- Tests: `tests/repo/test_emulator_check.py`,
  `tests/espressif/emulator/esp8266/test_check.py`,
  `tests/beken/emulator/test_fault_suite.py`: the order of readout, set and
  run; which time each firmware is held to; a backup file changed by one byte
  fails `backup_same`.
- Shown to fail: the same check run on a tree where `sonoff_kept.read` returns
  at once (a local edit, not committed) must print FAIL at the first firmware
  after the readout, as the prototype's first run did; and with
  `backup_same`'s second hash taken of a file touched by hand. Both logs kept.
- Machine time: the S20's check as [Tried](#tried-in-the-emulator) gives, on
  two emulators; a readout adds one run to one way of an ESP32's and a
  Beken's. Then every kind's check once, as fw-liberator-9v4 ran it.

### 5. Fault suites: the read of Sonoff's settings cut off

- `output.PHASES` gains `settings-read`, told as `sonoff_kept.read` begins.
- Each suite gets a point at it inside its backup step (the ESP32 suite's
  `STARTS_AT`, as `C3fb`; the ESP8266's and the Beken's B4), with the faults
  its other installer reads have: the network out longer than the tries, the
  device off, the tool killed. Each must end converted with the setting of
  now, after the run is started again as a person would; none may end
  converted with the backup's.
- For the phase to come, the scenario's device has a backup from before and a
  setting changed since: a start made so (`prep`), or the suite's own change
  through the stub before the run.
- `tools/repo/fault_coverage.py`: the situation is a conversion's alone
  (`NOT_EVERYWHERE`: a readout carries no setting); `suite_coverage.py`
  unchanged. `tests/repo/test_fault_coverage.py`, `test_suite_coverage.py`,
  each suite's tests.
- The attended scenarios need none new: no question or screen is added but the
  stop, which the end screens' tests hold.
- Shown to fail: with the stop taken out locally (the run going on with the
  backup's), the scenario's verdict must be a failure.
- Machine time: one point by three faults on each family, from the suites'
  saved starts.

### 6. (If question 5 is answered yes) The Wi-Fi the installer joined is read off the device

Its own commit and, by recommendation, its own issue: see question 5.

## What the owner is told

- **The read goes well**: nothing new. The log has `Sonoff's settings read off
  the device for this run (its backup of 2026-12-01 is left as it is).`
- **Carried**: as today, `Inching carried across: relay 1 goes off after 3 s.`
- **The device holds none the tool can read, or one not understood**: today's
  two lines, said of the settings and not of the backup: `Inching, if you had
  it set, not carried across: Sonoff's settings could not be read.` and `...
  are not understood.` One wording whichever was read; the log says which.
- **The read fails after its tries** (an ESP): `Sonoff's settings could not be
  read off the device (<why>), and this run carries them across, so nothing
  has been written over Sonoff's firmware: run this again, or switch the
  device off and on to go back to Sonoff's firmware.` On a Beken device, whose
  Sonoff firmware the installer replaced: `... so nothing more has been
  written: run this again.`
- **Only an earlier backup to go by**, after whatever was said: `These are as
  its Sonoff backup of 2026-12-01 had them: the device no longer held Sonoff's
  settings to read. Check they are still what you want.`

## Monitoring

- The report's `settings_read` (step 3), its column in migration 0007, the
  nightly line for `earlier backup`, and a line in
  `docs/what-the-tool-sends.md`.
- The stop is a failure of the run like any other, classed `device-lost`, at
  step C3 or B4: the reports already count failures by step and class.
- `inching` and `interlock` in the report keep their words; `not read` now
  means the device's settings where they were read off it.

## Risks

- **A read where there was none**: a run with a backup from before now reaches
  the installer at C3, not first at D5. On its own network that asks the
  person to join it one step sooner, not more often.
- **Stopping where a run used to go on**: only where a read of a few sectors
  fails after its tries, through the installer the next step needs for far
  more.
- **A kind's settings holding a secret under a key not expected**: the ESP32's
  dictionaries are cut down to the keys named, and a test searches the records
  for the fixture's secrets; a new kind's reader must pass it.
- **The ESP32 check gains a readout**: not tried here; if `public_devices`
  cannot run one, the second conversion after a way back (`--back`) gives the
  same backup-from-before, at more machine time.
- **What landed while this was planned** (main 683eb2060 to 9a18bbd08, read):
  none of `installer.step_backup`, `routes/esp8266/helper.py`,
  `routes/beken/helper.py`, `inching.py`, `interlock.py`, `motor.py` or
  `records.py` changed, and the prototype's patches still apply. What a
  builder meets: a device's address may now be none on a run carried on
  (`routes.hold_to_its_device`, `RunState.require_address`), so
  `sonoff_kept.read` takes the installer from `reach`, never from
  `device_ip`; migration 0007, `alerts.js`, `reports.js`, the schema,
  `report_data.py` and `fault_coverage.py` have new entries to add beside,
  not over; `failures.py` has new patterns, the stop's words must not fall
  to one of them by accident. F4's keeping of an identity only where it is
  the device's own does not touch the identity's row above: the backup's is
  still taken first by the installer.
- **The Beken work in progress**: the read uses `ef40.live`, as
  `outlet_settings.kept` does today, so a fault in reading the store is one
  fault in one place; its fix is that work's.

## Not known

- Whether any ESP32 kind's `user_usual` or `channel_params` holds something
  private under a key this plan does not name: the reason the records keep
  named keys only.
- How long the reads take on a real device: emulated and inferred only.
- Whether a Sonoff update can change the form an ESP8266 kind keeps its
  settings in, between a backup and a conversion.
- Whether the meter calibration or the identity can change after the factory:
  nothing read says so.
- What eWeLink's record says of a motor's travel and wall switches: not looked
  at, as the record is not used.
- Whether the Espressif check can run a readout through `public_devices` as it
  is.
- What a half-written NVS partition parses to: the reason the read is kept to
  where Sonoff's firmware is whole.
- The fresh read on an ESP32 and on a Beken device: the prototype was the
  ESP8266's alone.

## Questions for the maintainer

1. **Stop, or go on, where the read fails after its tries?** Recommended:
   stop, on every chip. The read is a few sectors through the installer the
   next step needs anyway; going on means choosing between an old value and
   none for a motor's relays.
2. **Is an earlier backup's value ever a fair stand-in?** Recommended: only
   where the device no longer holds Sonoff's settings, given as today and said
   to be the backup's with its date, reported and counted. Never because a
   read failed.
3. **`--no-backup` now carries the settings** (it reads their sectors, keeps
   no file). Recommended: yes; it is what the option's user expects, and it
   ends a Dual R3 in motor mode being made two relays unsaid.
4. **The motor's mode remembered in `device.json`**, over an older backup, on
   a later move. Recommended: yes. Without it the fix makes one case worse.
5. **The Wi-Fi**: `wifi_the_installer_joined` and the ESP8266's `kept_wifi`
   take an earlier backup's for what the installer joined with. Recommended:
   its own issue, medium priority: read the `nvs` partition through the
   installer at that moment (ESP32), and on the ESP8266 the device before the
   backup. The failure today is loud and the tool recovers by asking.
6. **The ESP8266's settings form is checked only as a backup is read.**
   Recommended: its own issue, low priority, after finding out whether any
   update changes it.
7. **Sonoff's inching in the device's record of the run**, so a run carried on
   at another computer after S1 or I1 has it. Recommended: not now; such a run
   says it is not carried, as today.
8. **The pages on going back**: say that the device returns as it was when
   backed up. Recommended: yes, in step 2.

## Tried in the emulator

On the emulated S20 (bekensim image built from e5304b396e2cfb97), main at
683eb2060, `emulator_check.py sonoff-s20`, two emulators, twice side by side.
Both runs had `prototype/check.patch`: the way that reads out first has
1,800 s set before the readout and 3,599.5 s after it. What each printed is in
`evidence/`.

| | Without the read | With `prototype/product.patch` |
|---|---|---|
| The readout, 1,800 s set before it | reported as set | reported as set |
| 3,599.5 s set after it | taken | taken |
| B4 of the conversion | "backed up already", nothing read | "backed up already", then 12,288 bytes read through the installer in 0.28 s, the record holding 3,599,500 ms; the step took 4 s with reaching the installer |
| Tasmota after it | **FAIL: "relay 1 is to go off after 3599 s, and goes off after 1800 s"**; the log has the backup's record, 1,800,000 ms | PASS: 3,599 s, and off by itself on its pin |
| Back on Sonoff's firmware from Tasmota | not reached | PASS: it reports 1,800 s, the backup's, written back |
| The other way (no readout: to ESPHome and back) | PASS | PASS |
| The backup after the whole way | - | `flash.bin` has the SHA-256 its manifest gave it at the readout, both files read-only, last written at the readout |
| Time | 11 minutes to the failure | 16 minutes, exit 0 |

What this shows: the fault, as the issue has it; that the three sectors read
through the installer at B4 hold the setting of now, in a third of a second;
that inching given that record carries it; that the way back gives the
backup's settings, not the latest; and that a check of this shape fails
without the read and passes with it.

What it does not show: the ESP32's and the Beken's read (the same call on
other sectors, not run); interlock and a motor's mode (the same records'
other fields, not run); a read that fails; a run stopped and carried on
between B4 and F4; the shared module, of which the prototype has none.

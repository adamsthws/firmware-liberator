# Plan: a POW Elite conversion refuses another board (fw-liberator-o1i)

Marks: **[code]** read in this repository's code; **[seen]** seen in a stored
dump, readout or emulator run the docs record; **[assumed]** neither, with
what it rests on.

## 1. Summary

- The issue's comment is half right. The installer sets no pin, so it reads
  with whatever pull-ups are on when it runs. But it starts by a software
  restart from Sonoff's firmware, which leaves the pins' set-up as Sonoff's
  firmware made it, and the one real readout shows exactly that. So the
  pull-ups on GPIO21 and GPIO23 are very likely still on at the reading. The
  installer does not say so, and that is the gap.
- A reading can be trusted when the installer also says which pins have their
  pull-up on: one more read-only `/info` line. A pin read low with its pull-up
  on is held low by the board. A pin read high is not held low, pull-up or not.
  A pin read low with no pull-up known is not known.
- The rule refuses only on a reading that contradicts the kind's board. Not
  known goes on, logged and reported. A good 16 A board holds both pins low, so
  it can never read high: the rule cannot refuse it falsely as long as Sonoff's
  own table is right, since Sonoff's firmware decides by the same pins.
- The emulator has input registers; what it lacks is a faithful `IO_MUX`. It
  cannot present the levels to the installer without a new image. The refusal
  is shown by unit and route tests; the reading itself only on a real device.

## 2. Facts

### Sonoff's firmware

1. 1.2.0 reads GPIO21 and GPIO23 once at start-up, each an input with its
   pull-up on: both low the 16 A board (relay GPIO13), 21 low and 23 high the
   20 A (latching pair GPIO2/GPIO4), 21 high a third latching board (26 A).
   **[seen]** read in 1.2.0's code, recorded in
   `devices/sonoff-pow-elite/README.md`; 1.0.0 read for GPIO23 alone.
2. In the emulator 1.2.0 drives GPIO13 only with both held low, the latching
   pair otherwise. **[seen]** same page, and the 20 A's.
3. The settings and factory data say POWR316D on either board; the tool tells
   the kinds apart by eWeLink's product model alone. **[code]**
   `kinds.py` (`SONOFF_POW_ELITE`, `SONOFF_POW_ELITE_20A`, `SONOFF_POWR316`,
   one `stock_model` and `wrapper_model`, `product_model_decides`).
4. Whether a 20 A board leaves GPIO23 floating (relying on the chip's pull-up)
   or pulls it high itself is not known: no real 20 A has been read.
   **[assumed]** either.
5. The POWR316 is taken to have the 16 A's board. **[assumed]** its page says
   so; no real one read.

### The installer's reading

6. `info_gpio` (`firmware/helper/espidf/main/platform_espidf.c`) reads
   `GPIO_IN_REG`/`GPIO_IN1_REG` and prints `pin=level` for each pin whose
   `FUN_IE` is on in `IO_MUX`, and names the others in `gpio input off`. It
   sets nothing: no pull-up, no input enable. `tests/repo/
   test_published_artifacts.py` (`test_info_only_reads`) holds it to that.
   **[code]**
7. Only the ESP-IDF layer (ESP32 and ESP32-C3, one source file) has these
   lines. The ESP8266 and Beken helpers have none. **[code]**
8. The helper has no other GPIO code, and restarts with `esp_restart`
   (`plat_restart`). **[code]**
9. A software restart on an ESP32 resets the CPUs and a few peripherals, not
   `IO_MUX` or the GPIO registers; a power cycle resets them. **[assumed]**
   from ESP-IDF's documentation of `esp_restart`, from memory: the builder
   cites the page.
10. After a power-on reset GPIO21 and GPIO23 have their input on and no pull,
    and the strapping pins GPIO2 and GPIO5 have their input on. **[assumed]**
    from the ESP32 datasheet's IO_MUX table, from memory: the builder cites it.
11. The one real readout of a POWR316D (stock 1.2.0, installer 4.4.7) says:
    levels `21=0 23=0`, and also `17=0 19=0 22=0`; input off on
    `2 4 5 13 18 25 26 27` and 32 to 39. **[seen]** its `info.txt`.
12. From 10 and 11: GPIO2, 5, 13 and 18 with their input off are not at their
    reset state. Nothing in the installer turns an input off (6, 8), so
    Sonoff's firmware did, driving them as outputs, and that set-up outlived
    the restart into the installer. So `IO_MUX` was not reset, as 9 says, and
    the pull-ups Sonoff's firmware put on GPIO21 and GPIO23 were in all
    likelihood still on when 11 was read. **Inference**, resting on 9 and 10;
    the readout cannot show a pull-up, as 4.4.7 does not report one.
13. GPIO17, 19 and 22 read 0 in that readout. If they are unconnected, a
    floating pin with no pull-up reads 0 on this device, which is the miss the
    issue's comment fears. **[assumed]** what is on them is not known.
14. So: on the route from Sonoff's firmware the reading is probably a trusted
    one already, but nothing the tool receives says so; after a power cycle
    into the installer (possible only once Sonoff's firmware no longer starts)
    it is not.

### The tool

15. The installer's `/info` is read once in a run from Sonoff's firmware:
    `installer.require_known_layout` calls `bridge_info`, logs it
    (`device_facts.info_lines`) and keeps the chip's facts (`note_hardware`).
    It runs in C3 (`step_backup`) after the backup, only while no step that
    writes over anything has begun (`AFTER_BACKUP`). **[code]**
16. `require_known_layout` is the precedent for refusing here: an `Abort`
    before D5, "switch it off and on to go back", and `table_refused` in the
    report with a nightly alert. `wifi_security.require_joinable` is the other:
    a family-neutral module, its outcome kept for the report, the firmware
    choice forgotten where nothing was written (`forget_choice`). **[code]**
17. C3 is also in the route from the installer back to Sonoff's firmware
    (`steps_for`, source `installer`, firmware `sonoff`). **[code]**
18. Up to C3 the device has had written: the installer into the spare app
    slot (by Sonoff's own updater, C2), the installer's otadata choice of
    Sonoff's firmware for the next start, and the run's record in the last two
    sectors of the installer's own slot (`keep_record`). The bootloader, the
    partition table, Sonoff's running firmware and its settings are untouched;
    D5 is the first step that writes any of them. **[code]** What the spare
    slot held before C2, often Sonoff's previous version, is gone from C2 on
    (`firmware/helper/README.md`): that is every conversion's and every
    readout's cost, not the check's.
19. `installer.restart_into_sonoff` restarts the installer into Sonoff's
    firmware and waits for it; readouts end so (`readout_device.back_on_sonoff`).
    **[code]**
20. Status: `sonoff-pow-elite` is `testers-wanted` (converts);
    `sonoff-pow-elite-20a` and `sonoff-powr316` are `readout-wanted` (turned
    down before anything is sent, unless a test sets `AUTOFLASH_NOT_READY_YET`).
    **[code]** `devices/status.json`.
21. A readout's `info.txt` carries every `/info` line by name
    (`device_facts.parse_info`, `readout_espressif.info_of`); nothing on the
    website names the gpio lines. **[code]** The builder confirms a new line
    passes the readout's checks.

### The emulator

22. "No input registers" is wrong. QEMU's `GPIO_IN_REG` and `GPIO_IN1_REG`
    work, the board sets them (`HELD_LOW` in `tools/espressif/emulator/board.py`,
    patch 0007), and Sonoff's firmware reads GPIO21 and GPIO23 there (2).
    **[code]**, **[seen]**
23. What is missing is `IO_MUX`. At the pinned QEMU commit `hw/misc/
    esp32_iomux.c` keeps what is written and resets every pin to `0x800`:
    input off, no pull. **[code]** read in the fork's source at that commit.
24. The emulator starts QEMU afresh at each device restart (`-no-reboot`,
    `tools/espressif/emulator/README.md`), so the installer always meets the
    reset values: every pin `gpio input off`, `gpio levels` empty. **[seen]**
    `docs/espressif-research.md`, "What a backup logs". Its reason there ("no
    pads") is to be corrected.
25. So the emulator cannot present GPIO21/23 to the installer, with or
    without pull-ups, unless QEMU's `IO_MUX` starts as the chip's and is
    carried across the supervisor's restart of QEMU: a patch and a
    `container/` change, so a new image everywhere. **[code]**
26. `HELD_LOW` is a second copy of the boards' pins, beside the pages'. **[code]**

## 3. Design

### 3.1 The rule, in one place

- **`kinds.Kind.board_pins`**: `tuple[tuple[int, bool], ...]`, default `()`.
  The pins by which the kind's Sonoff firmware knows its board, each with
  whether the board leaves it high (`True`) or holds it low (`False`).
  - `sonoff-pow-elite`: `((21, False), (23, False))`
  - `sonoff-powr316`: the same (fact 5)
  - `sonoff-pow-elite-20a`: `((21, False), (23, True))`
- **`tools/autoflash/board_check.py`** (new, family-neutral, as
  `wifi_security.py` is): pure functions over a kind and the installer's
  `/info` lines.
  - Each of the kind's pins is read as one of: `low` (level 0 and the pin in
    `gpio pull-ups`), `high` (level 1), `unsure` (level 0, pull-up not said),
    `unread` (input off, no such line, or a value that does not parse).
  - `another`: some pin expected low reads `high`, or some pin expected high
    reads `low`. `fits`: every pin reads as expected (`low` or `high`).
    `not-known`: anything else. A kind with no `board_pins` has no check.
  - For `another`, the kind it looks like: the kind of the same
    `wrapper_model` whose `board_pins` the reading fits, if any.
- `board.py`'s `HELD_LOW` is then derived from `board_pins` (the pins with
  `False`), not listed again. `board.py` is not hashed into the image's tag.

The opposite refusal (a 16 A board named a POWR320D: GPIO23 `low` where high
is expected) and the third board (GPIO21 `high` on any of the three kinds,
looking like no kind) fall out of the same comparison with no code of their
own. Nothing wider: no kind for the third board, no check on any other device,
no check in readouts.

### 3.2 The installer says the pull-ups (recommended)

One more line from `info_gpio`, after `gpio input off`:

    gpio pull-ups: 21 23

the pins among those read whose `FUN_PU` is on in `IO_MUX`. `REG_READ` only,
so `test_info_only_reads` still holds. A classic ESP32 keeps its RTC-capable
pins' pulls in other registers, so those pins are never named: the README says
so, and the rule reads an absent pin as not said, which costs power, not
correctness. GPIO21 and GPIO23 are not RTC pins.

- In the ESP-IDF layer for both chips, not the ESP32 alone: the source is one
  file, the two stay alike, and the ESP32-C3's line is one a real S60 could
  show, the most converted device (section 5).
- Bridge 5.0.0 is unreleased: no version bump, no handling of a "5.0.0 without
  the line". Both ESP-IDF images are rebuilt (`update_firmware.py esp32 bridge`,
  `esp32c3 bridge`), `artifacts/firmware.json`, `SHA256SUMS` and
  `artifacts/README.md` follow, both chips' helper checks run again, and the
  ESP32 and ESP32-C3 saved starts are made again. The ESP8266 and Beken
  images are untouched.

**The tool-only way, weighed.** With no installer change the rule still
refuses every `high`, and so still cannot refuse a good 16 A falsely. What it
loses: every pass is `not-known` (a low is never trusted), the opposite
refusal never fires, a 20 A readout cannot say whether its lows are real, and
reports can never show the check working. A proxy is possible (take Sonoff's
set-up as still in place when the pins it drives are `gpio input off`), but it
is fact 12's inference built into the tool, on one readout and two facts from
memory. The line costs about ten lines of C and one rebuild, and it is cheap
only now: after 5.0.0 is released it is a new bridge version and a second form
of answer to carry. Recommended: the line.

**Not recommended:** the installer turning a pull-up on itself. It would give
a trusted reading after a power cycle too, but it changes a board's pins from
firmware that knows nothing of the board, against the installer's rule (sets
no pin), for a case (3.3) that is rare.

### 3.3 When it is asked

Once: in C3 (`installer.step_backup`), beside `require_known_layout`, from the
same `/info` answer, when the run goes to Tasmota or ESPHome.

| Run | Asked | Why |
|---|---|---|
| From Sonoff's firmware to Tasmota or ESPHome | yes, at C3 | the installer came by Sonoff's own update; the pull-ups are as Sonoff's firmware left them |
| Begun on the installer, nothing written over yet, to Tasmota or ESPHome | yes, at C3 | the same step; where the installer was power-cycled into, the lows read `unsure` and the run goes on |
| Begun on the installer past D5 | no | C3 asks nothing then, as for the layout |
| To Sonoff's firmware, from anywhere | never | the way back is never blocked; the route test holds it |
| Between ESPHome and Tasmota | no | no C3; the pins are as that firmware left them, and a wrongly converted device shows it by its relay |
| Updates | no | the same |
| Readouts | no | evidence only; the new line lands in `info.txt` by itself |

At a refusal the device holds: Sonoff's firmware, bootloader, partition table
and settings as they were; the installer and the run's record in the spare
slot; the computer has the backup C3 just took. The tool restarts the
installer into Sonoff's firmware itself (`restart_into_sonoff`) and says it is
back, or, where that fails, says to switch it off and on. Sonoff's next update
writes over the spare slot. Nothing of Sonoff's is lost beyond what C2 costs
every run (fact 18). The firmware choice is forgotten as `require_joinable`
forgets it.

### 3.4 Each outcome

| Reading | Outcome | Run |
|---|---|---|
| every pin as the kind's board has it, lows with pull-ups on | `fits` | goes on, log only |
| a pin against the kind's board | `another` | refused |
| a low with no pull-up said (earlier installer, power-cycled installer) | `not-known` | goes on, log only |
| input off, no gpio lines, no `/info` (the emulator; an installer before 4.4.5; no answer) | `not-known` | goes on, log only |
| a line that does not parse | `not-known` | goes on, log only |

All four combinations of the two pins are one of Sonoff's three boards, so a
reading that fits no board does not exist for these kinds; GPIO21 high is the
third board, refused as looking like no kind.

**Not known goes on.** The check is a second net under eWeLink's product
model, which has never been seen wrong. Refusing on not-known would refuse
every emulator run and every good device whose installer cannot say, on the
evidence of one readout. No question is asked and no override is offered: a
refusal needs a reading that Sonoff's own firmware would act on the same way.

**False refusals.** A 16 A board that works on 1.2.0 holds both pins low, or
1.2.0 would drive the wrong relay on it; held low, a pin reads 0 with or
without a pull-up. So a false refusal needs Sonoff's table misread, or a
16 A board on which 1.0.0 (which read GPIO23 alone) ran with GPIO21 not held
low and which 1.2.0 would then break. Neither is known; the reports (3.6)
would show the first one.

### 3.5 What the person sees

- Refused, from the kind's page link and no more than is needed, for example:
  "this device's board is not a POWR316D's: Sonoff's firmware tells its boards
  apart by GPIO21 and GPIO23, which read as a POWR320D's (low, high), whose
  relay is on other pins. Nothing was written over its Sonoff firmware, and it
  is back on it." Looking like no kind: "...which read as no board this tool
  knows". Restart failed: "...switch it off and on to go back to it."
- `fits` and `not-known`: nothing on screen; one line in the log.
- No MAC, address or name is in any of it: pins and model names only.

### 3.6 What the report says

- `board_check`: null for a run that never asked; else the outcome
  (`fits`, `another`, `not-known`), each of the kind's pins with how it read
  (`low`, `high`, `unsure`, `unread`), and the kind it looks like or null.
  A board's two pins say nothing of a device or account.
- A failure class of its own, `another-board` (`failures.py`), so the stop is
  not counted as a layout.
- Website: the schema (`tools/repo/report_schema.py`, `report-schema.json`),
  columns in `reports.js`, added to the release's pending migration, and the
  nightly email: yesterday's `another` by device and reading, and the count of
  `not-known` beside `fits` on kinds that have a check. `website/README.md`
  gets the query. As `table_refused` and `home_wifi` are done.

## 4. Tests

Each is written first and shown failing before the code it needs.

**Unit**

- `tests/autoflash/test_board_check.py` (new): the table of 3.4 for the 16 A
  kind; 23 high refused whatever `gpio pull-ups` says, looking like the 20 A;
  21 high refused, looking like none; the 20 A kind: fits with 23 high,
  refused with 23 low under a pull-up (looks like the 16 A), not known with 23
  low and none; the 4.4.7 form of answer (no pull-ups line) not known; the
  emulator's form (all input off) not known; `{}` not known; values that do
  not parse never raise; a kind with no `board_pins` has no check.
- `tests/autoflash/test_kinds.py`: the three kinds' pins; the POWR316's are
  the POWR316D's; kinds of one `wrapper_model` with differing pins are told
  apart by some reading; only kinds whose helper reports pins have any.
- `tests/espressif/emulator/test_board.py`: the board's held-low pins come
  from `board_pins`.
- `tests/autoflash/routes/espressif/test_installer.py`: C3 with `/info`
  saying 23 high stops before D5, restarts into Sonoff's firmware, keeps the
  outcome, forgets the firmware choice; the restart failing changes the last
  words; `fits` and `not-known` go on with a log line and nothing on screen;
  the route to Sonoff's firmware is never refused, 23 high or not; past D5
  nothing is asked.
- `tests/autoflash/test_failures.py`, `test_report_data.py`, the schema's
  tests, and the website's (`reports`, `alerts`, `database`, fixtures).
- `tests/espressif/test_device_facts.py`: the new line reaches the log.
- `tests/repo/test_published_artifacts.py`: each ESP-IDF chip's published
  bridge holds `gpio pull-ups:`; fails until both are rebuilt.

**Emulator**

- `.venv/bin/python tools/espressif/emulator/helper_check.py esp32 esp32c3`,
  with a new check that `/info` has the `gpio pull-ups` line: fails on the
  images as published today, passes on the rebuilt ones. It shows the line
  exists, not that it is right: every pin is input off there (fact 24).
- No regression, the 16 A: `.venv/bin/python tools/espressif/emulator/
  public_dump.py sonoff-pow-elite`, then `tools/espressif/emulator/
  unattended-test.sh --stub-cloud --fresh --device=<the MAC it prints>`, to
  Tasmota and to ESPHome: exit 0 as before, and the run's log now has the
  not-known line and its report `board_check` `not-known`. Only the line and
  the field fail first; the conversion passes before and after.
- The same for the 20 A's copy with `AUTOFLASH_NOT_READY_YET=1`.
- The ESP32 and ESP32-C3 suites that start from saved starts, once those are
  made again.

**Not shown in the emulator:** the refusal itself, and a `fits`. It cannot
present the pins to the installer (fact 25).

## 5. Real devices only

Stated plainly, none of this is proven by the change:

1. That the pull-ups outlive the restart into the installer on a POW Elite
   (fact 12): a readout of a real POWR316D with the rebuilt installer, showing
   `gpio pull-ups` naming 21 and 23. A readout converts nothing.
2. That a real 20 A reads 21 low and 23 high: a readout of one, which its
   page already asks for; the new line says whether its low is real.
3. The mechanism on the other chip: a readout of an S60 (ESP32-C3) showing any
   pin Sonoff's firmware pulls up in the line. It shows the line and the
   persistence on that chip, not the Elite's pins. A real device is touched
   only when the maintainer says.
4. Until 1 is seen, a 16 A conversion's check may read `not-known` on every
   real device, and the check then does nothing. The reports will show which.

## 6. Docs

- `firmware/helper/README.md`: the `/info` table's new row, RTC pins' limit.
- `docs/espressif-research.md` ("What a backup logs"): the pull-ups line; the
  emulator's reason corrected (facts 22 to 24); what the real readout showed
  (facts 11 to 13), marked as inference where it is.
- `devices/sonoff-pow-elite/README.md`: the conversion's check, what it
  refuses and when it cannot tell. `devices/sonoff-pow-elite-20a/README.md`
  and `devices/sonoff-powr316/README.md`: the same rule the other way, and
  what a readout would now show.
- `docs/what-happens.md` (the stop before anything is written),
  `docs/what-the-tool-sends.md` (`board_check`), `docs/adding-a-device.md`
  (`board_pins`), `docs/emulator.md` and `tools/espressif/emulator/README.md`
  (the known gap reworded; `HELD_LOW` from the kinds), `website/README.md`.
- `CHANGELOG.md`, under the unreleased version: the refusal, the installer's
  new line.

## 7. Commits

1. The installer's line, both images rebuilt, their pins and docs, the helper
   check's new check.
2. `board_pins`, `board_check.py`, the board's pins derived from the kinds.
3. C3 asks; the refusal, its failure class, report field, schema, website
   columns and alert; pages and changelog.

## 8. Risks

- The check never reads better than `not-known` on real devices (5.4): it
  costs nothing then, and the reports say so.
- Sonoff's table misread, or a firmware version with another table: a false
  refusal of a good device, which goes back to Sonoff's firmware unharmed and
  shows in the nightly email. Only 1.2.0 and part of 1.0.0 were read.
- A 20 A board that leaves GPIO23 floating, reached with no pull-up on: read
  `unsure`, passed. The miss is reported as `not-known`, not as `fits`.
- The rebuild changes both ESP-IDF images once more before release.
- The POWR316's pins are an assumption (fact 5); it does not convert yet.

## 9. Open questions for the maintainer

1. **The installer's line now, or the tool alone?** Recommended: the line,
   now, while 5.0.0 is unreleased (3.2). The tool alone is a real alternative
   if one more rebuild and the saved starts cost too much this week: the rule
   and everything else stay as planned, every pass reads `not-known`, and the
   line would then be a later bridge version.
2. **Both ESP-IDF chips, or the ESP32 alone?** Recommended: both, alike, and
   a readout of an S60 can then show the mechanism. The ESP32 alone saves the ESP32-C3's
   rebuild and saved starts.
3. **The emulator's `IO_MUX`** (a patch and the supervisor carrying it across
   a restart, so the refusal could be shown end to end): recommended not in
   this change, as it means a new image everywhere; an issue of its own, for
   the image's next.
4. **Not known goes on** (3.4): recommended. The other answer, refusing a
   16 A conversion that cannot be checked, is not workable before a real
   readout shows the line (5.1).
5. **Is it worth having?** No device is known to have been named wrongly by
   eWeLink, so the refusal may never fire. It is worth its small cost for two
   things: it cannot harm a good device, and the line turns every readout and
   report of these boards into evidence the pages lack. Without the line it
   is worth little: a check that cannot say whether it checked.

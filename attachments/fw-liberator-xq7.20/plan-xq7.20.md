# Plan: fw-liberator-xq7.20, the POWR316 (POW Origin) as a full kind, Readout wanted

Pattern followed: the POW Elite 20A's (51beab7a1 kind, ae71f0c05 proof). Nothing below was run in
an emulator; the firmware findings are from reading code, the pins from the two public pages.

## 1. What was found (read this first: it changes two boards already landed)

### 1.2.0 reads two pins, GPIO21 and GPIO23, and knows three boards

Read in eWeLink's 1.2.0 update (the file public_copies pins; app text at 0x400d0020). At start-up
(0x400ddc1c-0x400ddc5b, 0x400ddf31) it sets GPIO23 and GPIO21 as inputs with pull-ups, reads each
once, and stores a board type at 0x3ffbf1cd:

| GPIO21 | GPIO23 | type | relay (0x400dca10) | current limit / power (0x400e28ec, 0x400e3dc2) |
|---|---|---|---|---|
| low | low | 1 | GPIO13 plain | 17000 mA, 4000 W -> the 16 A board |
| low | high | 2 | latching, GPIO2 on / GPIO4 off, 75 ticks | 21000 mA, 5000 W -> the 20 A board |
| high | any | 3 | latching, same pair | 26000 mA, 6250 W -> a 25 A-class board no page here names |

- Nothing else is read: no setting, factory field or display probe. The type has three readers
  only (the relay switch and the two limit tables). The firmware has **no display-less variant**.
- So a POWR316 on this firmware can only be **type 1: GPIO21 low and GPIO23 low**, the same straps
  as the POWR316D, its TM1621 pins (14/25/26/27) driven with nothing on them. Its published pins
  agree: the 316D's without the display. The firmware cannot tell a POWR316 from a POWR316D; only
  eWeLink's product model does.
- A real POWR316D's readout (private, captures/readouts-powelite-2026-12-08) has `21=0 23=0`:
  type 1, as it must be. (It also has 19, 20, 22 = 0: the installer reads without pull-ups, so a
  0 there may be a floating pin. See o1i below.)
- 1.0.0 was not re-read for this. The page's account of it (GPIO23 only) fits what the emulator
  showed: 1.0.0 with GPIO21 high drove GPIO13.

### Consequence: bug in the two landed boards, under 1.2.0

The emulator idles every input high, and `board.HELD_LOW = {"sonoff-pow-elite": (23,)}`. So on
1.2.0, by the code read:
- the POW Elite's `--copy 1.2.0` (GPIO21 high, 23 low) is **type 3**, not a 316D: latching pulses,
  GPIO13 never raised;
- the POW Elite 20A's copy (both high) is **type 3**, not type 2. Its relay behaves alike, so the
  20A's proof (refusal, whole readout) stands, but "run on a POWR320D's board" is not true yet.
Not seen in an emulator: the proof stage must show it (section 6, step 1).

### What is not known
- **The POWR316's firmware name.** Accounts show its stock model `SN-ESP32D0-POWR3-01`, never a
  version. FlashDumps (pinned commit) has no POWR316 file (only POWR316D, and POWR3, an ESP8266).
  `wrapper_model = FWSW-E32POWP-POWPRO-ESP32D0WDV3` is therefore an assumption. It fails safe:
  `readout.whole_readout` sends the reading program only when the name eWeLink's own offer gives
  equals it; under any other name a real POWR316 stops at the first stage and the name is logged.
  If the name matches, the device takes the 316D's own file, so the 316D's layout holds.
- Its partition table, bootloader, factory data, strap levels: what a real readout would show.

### Pins and meter (public, the two agree)
- Blakadder, https://templates.blakadder.com/sonoff_POWR316.html :
  `{"NAME":"Sonoff POWR316","GPIO":[32,0,0,0,0,576,0,0,0,224,0,0,3104,0,320,0,...0],"FLAG":0,"BASE":1}`
  = the 316D's template with its four TM1621 entries (9280, 9184, 9248, 9216) zero.
- ESPHome, https://devices.esphome.io/devices/sonoff-powr316-16a/ : button GPIO0 (active low),
  Wi-Fi LED GPIO5, relay GPIO13, CSE7766 RX GPIO16 (4800, even), status LED GPIO18 (low = on).
- Meter chip: **CSE7766** (both pages). No display.

## 2. Commits (each tested in its own detached worktree, landed ff-only)

**A. "POW Elite boards: GPIO21 held low, as Sonoff's 1.2.0 reads it"** (the found bug, its own commit)
- `board.py`: `HELD_LOW = {"sonoff-pow-elite": (21, 23), "sonoff-pow-elite-20a": (21,)}`; comment
  rewritten with the table above. (board.py is not in an image tag's hash: no new image.)
- Pages: `devices/sonoff-pow-elite/README.md` "Which relay Sonoff's firmware drives" (the 1.2.0
  table, the third board, the real one's `21=0`); `devices/sonoff-pow-elite-20a/README.md` (its
  board: GPIO21 low, GPIO23 high; real one's levels wanted for both pins);
  `docs/espressif-research.md` l.30-37; `tools/espressif/emulator/README.md` l.375 (`HELD_LOW`
  paragraph); CHANGELOG only if it changes what a person sees (it does not: emulator only).
- Tests, `tests/espressif/emulator/test_board.py`:
  - pow-elite args: `gpio_in` value `0xff5fffff` (was `0xff7fffff`) - fails on the old HELD_LOW;
    the same value in ButtonTests l.426, and the release test l.435 (pin 23 stays low, add 21).
  - 20A: `gpio_in` `0xffdfffff`; take it out of `test_other_boards_leave_the_inputs...` - fails
    while the 20A is not listed.
  - new: every kind whose `stock_model` is `SN-ESP32D0-POWR3-01` is in HELD_LOW with 21 (no board
    of this firmware may be left as the unknown third type) - fails for a new sibling added without it.

**B. "POWR316: a kind of its own, Readout wanted"**
- `kinds.py`: `SONOFF_POWR316`, key `sonoff-powr316` (folder, badge and status file exist),
  esp32, `short="POWR316"`, `product=re.compile(r"POWR316")`, the shared stock and wrapper model,
  Blakadder's template above, `layout="sonoff-dual-ota"`, `has_meter=True`, `has_relay=True`,
  `sensors=()`, `product_model_decides=True`, `example_product_model="POWR316"`; in `EVERY` after
  the 20A. Comments on the three kinds say the firmware cannot tell the POWR316 from the 316D.
  `product_of` uses fullmatch, so `POWR316` and `POWR316D` never cross: no `not_products` needed.
- `public_copies.py`: `sonoff-powr316` joins the `dict.fromkeys` of the POW Elite's file.
- `public_dump.py`: `"sonoff-powr316": dataclasses.replace(POW_ELITE_1_2_0, number=17)`
  (17 is free; MAC 12:34:56:e3:2d:11); the POW_ELITE_1_2_0 comment names all three.
- `board.py`: `"sonoff-powr316": (21, 23)`. `Wiring.of` gives the 316D's (cse7766, RX 16, Channel(13)).
- `devices/sonoff-powr316/`: `esphome.yaml` = the 316D's without `display:` and the button's
  long-press display action, `liberator.sonoff-powr316`, overload 3680 W as the 316D's;
  `esphome.md`; README rewritten on the 20A's layout (Where it stops, table with Firmware name
  row, pins with both sources, "Which relay", Files). It says plainly: the firmware name is
  assumed, and what a real readout would settle.
- Build and pin: `update_firmware.py esphome --device sonoff-powr316` (2026.10.0-1) ->
  `artifacts/` bin, `firmware.json`, `SHA256SUMS`, `artifacts/README.md`, `NOTICES.md`, `.gitignore`.
- Out of `devices/listed.json`; `devices/status.json` -> `readout-wanted` (moved up beside the
  20A); `tools/repo/device_status.py`; `tools/repo/report_schema.py` (-> `website/api/report-schema.json`).
- Rows and lines: `README.md` table (moved up), `devices/README.md` (out of "listed without a
  kind", a row in "Not converted yet"), `website/public/llms.txt`, `docs/espressif-research.md`
  (table row + the paragraph: three kinds on one stock model), `docs/emulator.md` l.471,
  `CHANGELOG.md` (as the 20A's entry), the 316D and 20A pages' cross-links.
- Tests, and how each fails:
  - `test_kinds.SiblingTests.PAIRS` += `(SONOFF_POW_ELITE, SONOFF_POWR316)`: fails if either is
    found by the other's product model, without one, or if the status converts.
  - new `test_the_powr316_is_the_16a_without_its_display`: template == 316D's with the TM1621
    entries zero, Relay1 on GPIO13; fails on any other pin differing.
  - new: `for_account("POWR316", stock)` is None, `among=EVERY` is SONOFF_POWR316;
    `for_account("POWR316D", ...)` stays SONOFF_POW_ELITE; `"POWR320D"` the 20A (three-way).
  - `MeterTests.published` += the POWR316's array.
  - new ESPHome test: config has GPIO13 relay, GPIO16 UART, no `tm1621`, no GPIO14/25/26/27.
  - `test_readout` sibling loop += SONOFF_POWR316 (whole under the shared name, nothing under another).
  - `test_public_dump.SiblingCopies.SIBLINGS` += `sonoff-powr316`; the MAC-uniqueness test covers 17.
  - `test_board`: Wiring == 316D's; args `gpio_in` `0xff5fffff`.
  - `test_esphome_shared.MeterTests` sets += `sonoff-powr316` (3 readings).
  - Held by existing tests once the kind exists: test_listed_devices, test_device_status,
    test_device_pages, test_firmware_names, test_site, test_report_schema, test_update_firmware.

**C. "POWR316 (and the POW Elite boards): proven in the emulator"**: pages and research say what
was seen, as ae71f0c05 did.

## 3. Emulator proof (on the test VMs, cloud stub, no AUTOFLASH_NOT_READY_YET)

1. **Board types under 1.2.0** (new; the 20A's proof had none). On each copy switch the device on
   through the stub and watch the board's outputs:
   - `sonoff-pow-elite --copy 1.2.0` and `sonoff-powr316`: GPIO13 goes high, Sonoff's firmware
     reports about 230 V / 100 W. Control: the same on main before commit A, where GPIO13 never
     rises (shows the fix is what did it).
   - `sonoff-pow-elite-20a`: pulses on GPIO2/GPIO4, GPIO13 never. Type 2 against 3 differs only
     in limits: not observable here, say so.
2. **Refusal**: `--firmware tasmota` on a fresh POWR316 copy: exit 130 at the account's question
   (listed as not supported), nothing written, no update served, Sonoff still booting. With its
   status `testers-wanted` in a scratch copy the same run converts (the status is what refuses).
3. **Whole readout**: all stages, flash matching its hash, the API's code accepting it as POWR316
   1.2.0 under the shared name; back on Sonoff (ota_0, start lines, registered again); a second
   readout after a power cycle.
4. **Regression for A**: `emulator_check.py sonoff-pow-elite` (1.0.0 dump, GPIO21 now low) and the
   1.2.0 copy to Tasmota and back. Stop each emulator by name; check each exit status alone.

## 4. Risks
- **Mistaken for the 316D or 320D by the tool**: product model alone, fullmatch, all three
  `product_model_decides`; a device without a product model is none of them (tests above).
  A POWR316/POWR316D mix-up would drive the same relay pin; the 320D is the dangerous one and its
  pattern cannot match.
- **Assumed firmware name**: fails safe (section 1). The page must not state it as seen.
- **ESPHome/Tasmota for it are unproven on hardware**: published but never offered while
  readout-wanted, as the 20A's.
- **Commit A changes boards other sessions' suites use**: only emulator inputs; run step 4.
- A copy made on the 316D's flash shows the firmware and the tool's path, not a real POWR316.

## 5. fw-liberator-o1i (316D refuses when GPIO23 high): interacts, does not block
- Its rule needs widening: on 1.2.0 a 316D is GPIO21 low **and** GPIO23 low; GPIO21 high is the
  third (latching) board. Suggest a comment on o1i with the table.
- It cannot tell a POWR316 from a 316D (same straps expected); when the POWR316 converts, the
  same check should cover it.
- Doubt for o1i itself: Sonoff's firmware reads with pull-ups on, the installer without ("nothing
  is set"). A 320D's GPIO23 may be floating, not tied high, and could read 0 in the installer;
  the real 316D's 19/20/22 read 0 too. A real 320D's readout would say.

## 6. Questions for the user
1. Commit A corrects the POW Elite's and the 20A's emulated boards and pages: do it here (as
   planned, its own commit), or as an issue of its own first?
2. The kind's name: keep "Sonoff POWR316" (as listed), or "Sonoff POW Origin 16A" beside
   "POW Elite 16A/20A"? Planned: keep, key `sonoff-powr316` either way.
3. Is the assumed firmware name acceptable for a full kind (it only decides whether a real one's
   readout goes past its first stage), or wait for a first-stage readout that names it?
4. The third board type (26 A limit, latching, GPIO21 high) matches no listed product: record it
   on the POW Elite's page only (planned), or open a research issue?

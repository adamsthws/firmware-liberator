# Plan: POWR320D (xq7.18) and THR316D (xq7.19) become `readout-wanted` kinds

Planner's output only: nothing in the repository was changed. Paths are from
the repository root.

## 0. What was found while planning (new facts, to record in the repo)

**The TH firmware does not tell a THR316D from a THR320D.** Read in the public
dump's app (1.0.2, `Sonoff-THR320D.bin`, ota_0) and in eWeLink's 1.3.0 update
(`SONOFF_THR320D_(FWSW-E32THR3-THR3-ESP32D0WDV3)_ESP32_v1.3.0_user1.bin`,
SHA-256 `ec8251c2...de2d2f`, the file `public_copies.COPIES["sonoff-th-elite"]`
already pins). In 1.3.0:

- `0x400da38c` / `0x400da3a8` are "pin high" / "pin low" (`gpio_set_level(pin, 1|0)`).
- The relay's switch (`0x400db4e0`) does, with no branch on a model or a pin
  read: **on** = GPIO21 high, GPIO4 high, GPIO16 low, GPIO22 high, GPIO19 low,
  then starts the 75 ms timer `timerFor20ASw`; **off** = GPIO21 low, GPIO4
  low, GPIO16 high, GPIO22 low, GPIO19 high, same timer. The timer's callback
  (`0x400da40c`) lowers GPIO22 (after on) or GPIO19 (after off).
- Start-up (`0x400dae04`) does the same from the saved state.
- 1.0.2 has the same three call sites for 21, 22 and 19 (around `0x400daf10`,
  `0x400db054`, `0x400db5bb`).

So every switch sets GPIO21 to the level (the THR316D's plain relay, per
[Blakadder's THR316D template](https://templates.blakadder.com/sonoff_THR316D.html):
Relay1 on GPIO21) **and** pulses GPIO22/GPIO19 (the THR320D's latching pair).
Each board has only its own relay fitted. No board-ID pin: **the emulated
board needs no change for the THR316D**. Not read: 1.2.0, which is not
published (only 1.3.0 is in FlashDumps); say so on the page.

The builder should confirm this itself before writing it down (scripts kept at
`/tmp/claude-1000/s/758343276732/scratchpad/scripts/segs.py` and `xref.py`:
segments disassembled with `xtensa-esp32-elf-objdump -D -b binary -m xtensa
--adjust-vma=<segment address>`, the update's app starting at 0x64 in the
file; `xref.py DIR timerFor20ASw` finds the timer's set-up).

**Published templates** (fetched 2026-12-08, to cite on the pages):

- POWR320D: `[32,0,9313,0,9312,576,0,0,0,0,9280,0,3104,0,320,0,0,0,0,0,0,9184,9248,9216,0,...]`
  (https://templates.blakadder.com/sonoff_POWR320D.html): latching pair GPIO2
  and GPIO4, CSE7766 RX GPIO16, LEDs 5/18, display 14/25/26/27, button GPIO0.
  Agrees with what Sonoff's firmware drives (GPIO2 on, GPIO4 off).
  ESPHome has a page too (devices.esphome.io/devices/sonoff-pow-elite-20a/).
- THR316D: `[32,0,0,0,225,9280,0,0,0,321,0,576,320,9184,9216,0,0,224,0,9248,0,1,0,3840,0,...]`
  (https://templates.blakadder.com/sonoff_THR316D.html): relay GPIO21, dry
  contact GPIO4, the rest as the THR320D.
- POWR316 (xq7.20): `[32,0,0,0,0,576,0,0,0,224,0,0,3104,0,320,0,...]`: the
  POWR316D's pins without the display (relay GPIO13).

**FlashDumps has no POWR320D or THR316D file of its own**: the only POW and TH
ESP32 updates are the POWR316D 1.2.0 and THR320D 1.3.0 ones (checked at
`PUBLIC_COMMIT`).

## 1. The kinds

Keys stay the folders': `sonoff-pow-elite-20a`, `sonoff-th-elite-16a`.

### `tools/autoflash/kinds.py`

`SONOFF_POW_ELITE_20A` (after `SONOFF_POW_ELITE`) and `SONOFF_TH_ELITE_16A`
(after `SONOFF_TH_ELITE`), each written out in full like its sibling (no
`dataclasses.replace` of the sibling: the four no-default fields exist so a
kind cannot inherit wiring):

| Field | POWR320D | THR316D |
|---|---|---|
| `name` / `short` | `Sonoff POW Elite 20A` / `POWR320D` | `Sonoff TH Elite 16A` / `THR316D` |
| `product` | `POWR320D` | `THR316D` |
| `stock_model` | `SN-ESP32D0-POWR3-01` | `SN-ESP32D0-THR3-01` |
| `wrapper_model` | `FWSW-E32POWP-POWPRO-ESP32D0WDV3` | `FWSW-E32THR3-THR3-ESP32D0WDV3` |
| `tasmota_gpio` | Blakadder's POWR320D | Blakadder's THR316D |
| `layout` | `sonoff-dual-ota` | `sonoff-th-elite` |
| `has_meter` / `has_relay` / `sensors` | True / True / `()` | False / True / `("temperature", "humidity")` |
| `product_model_decides` | True | True |
| `example_product_model` | `POWR320D` | `THR316D` |

Add both to `EVERY` (each after its sibling; README/llms.txt rows follow that
order). Update the siblings' comments ("The 16 A alone: ...") to name the new
kind. `devices/status.json`: both `readout-wanted`; run
`python3 tools/repo/device_status.py` for the badges.

**What a readout-wanted kind needs**

- **Tasmota template: yes.** Not for a conversion (none is offered) but
  because the emulator's board wires the meter and button from it
  (`board.Wiring.of`, `board.inputs`), and
  `test_board.test_no_meter_where_the_kind_has_none` wants a meter's wiring
  wherever `has_meter`. Both templates are published; cite them on the pages
  ("Pins from ...").
- **`public_copies.COPIES` entry: yes** (`test_public_copies` wants one for
  every kind with a `wrapper_model`): the sibling's file and hash, as the two
  share the firmware.
- **ESPHome config, `esphome.md`, firmware pins: no** (recommended; open
  question 1). `tests/autoflash/test_kinds.NO_ESPHOME_YET` exists for exactly
  this ("the kinds with no ESPHome config yet, and why") and is empty: add
  both keys with the reason (nothing is installed on a kind only read out; a
  latching relay's config nobody has run is not kept as if it were ready).
  `test_device_pages.EsphomePageTests` must then skip those kinds and assert
  they have no `esphome.md`; the README's **ESPHome** bullet under Files says
  "none yet". No `artifacts/firmware.json` entry (the M5s have none either),
  no layout change, no `psram_mb`, no `sonoff_started` (the siblings' default).

**How they are told from their siblings.** Nothing new in `for_account`: each
pair shares a stock model and each kind's `product` names one model exactly,
with `product_model_decides` on all four. `for_account("POWR320D", model)`
finds the 20A kind by product among `EVERY`; it is not in `ALL` (not ready),
so a conversion gets `None` and the usual refusal, while `readout.py`
(`among=kinds.EVERY`, `status.reads_out`) reads it in full, under the firmware
name `whole_readout` checks against the kind's `wrapper_model`. With no
product model neither kind matches. The stub cloud and `emu.sh` go by the test
copy's `device.json` `product_model` (`example_product_model`) through the
same `for_account(..., among=EVERY)` (`device_identity.identity`,
`stub_cloud/firmware.kind_of`, `emu.sh kind_of`), so the copy made for
`sonoff-pow-elite-20a` is served as a POWR320D and given that kind's board.
`build_vendor_ota.build_wrapper` takes the first kind with the wrapper name
only to check the chip: the sibling's, the same chip.

### Every other place (all held by tests unless marked)

- `devices/listed.json`: remove both entries (`test_listed_devices`).
- `devices/sonoff-pow-elite-20a/README.md`, `devices/sonoff-th-elite-16a/README.md`:
  rewritten from the listed layout to a kind's (`test_device_pages`,
  `test_device_status`, `test_firmware_names`): `## Status` badge, `## Where
  it stops`, `## The device` with rows Chip, Firmware name, Flash, Stock
  model, then pins; a "Pins from" line; `## Files` with the Espressif bullets
  (Tasmota, ESPHome, Flash layout, Calibration, Back to Sonoff, How it is
  converted). Flash: "not known: no real one read yet" (the test copy's is the
  sibling's). "Where it stops": turned down for a conversion, read out in
  full; what the emulator showed (section 3); what a real readout would settle
  (GPIO23 high on a 320D, its table, its bootloader). The 16A's page gets
  "Which relay Sonoff's firmware drives" (section 0), the 20A's links to the
  16A sibling's existing section. Keep the Sources already on the pages.
- `devices/sonoff-pow-elite/README.md`, `devices/sonoff-th-elite/README.md`
  (and `esphome.yaml` header comments if they say "not supported"): link the
  sibling's page; the TH Elite's says its firmware drives both relays' pins.
- `devices/sonoff-powr316/README.md`: its "Same firmware model as" line still
  names both (test takes kinds' stock models too): check wording only.
- `devices/README.md`: two rows in "Not converted yet" (as the S20's), out of
  "Devices listed without a kind".
- `README.md`: both rows move from the listed part of the table to the kinds'
  part, in `EVERY`'s order, in a kind's row format.
- `website/public/llms.txt`: both lines move up into `EVERY`'s order, in the
  kind format ("Readout wanted. ...", as the S20's line 22); lines 11 and 13
  ("not the 20 A POWR320D") reworded (`test_site`).
- `website/api/report-schema.json`: regenerate with
  `tools/repo/report_schema.py` (device keys and names); run `npm test` in
  `website/` (hook does); check `website/test/*.mjs` for device lists.
- `tools/autoflash/routes/public_copies.py`: the two `COPIES` entries.
- `tools/espressif/emulator/public_dump.py`, `board.py` comment,
  `tools/espressif/emulator/README.md` (HELD_LOW paragraph): section 2.
- `docs/espressif-research.md`: the device table near line 21 (two rows: on
  the sibling's flash, readout proven), lines 30-31, and a short section on
  the TH firmware driving both relays; `docs/emulator.md` where it lists test
  copies; `docs/readouts.md` only if it lists readout-wanted kinds by name.
- `docs/device-research.md`: only if a `research.md` is added (not needed: the
  finding fits the page).
- `CHANGELOG.md`: one line under the unreleased version (two more devices read
  out in full).
- No change: `tools/repo/emulator_check.py` (`CHECKED` is the ready kinds; no
  CI job for a kind not converted, and `NOTHING_TO_RUN` is for ready kinds),
  `tools/espressif/layouts.py`, `artifacts/`, nothing under
  `tools/espressif/emulator/container|patches`, `emu.Dockerfile`, `UPSTREAM`
  (so no new emulator image: `board.py` and `public_dump.py` are outside the
  tag's hash).

## 2. Test copies and the board

`public_dump.py`:

- Name the POW Elite 1.2.0 recipe once (a module constant) and use it twice:
  `COPIES["sonoff-pow-elite"]["1.2.0"]` (number 14, unchanged) and
  `UPDATES["sonoff-pow-elite-20a"] = dataclasses.replace(<it>, number=15)`.
  Same flash but for the made-up identity; `make()` writes `product_model:
  POWR320D` from the kind.
- `UPDATES["sonoff-th-elite-16a"] = Update(<THR320D 1.3.0 file>, "ec8251c25abe772518acbe8fe7d72b9a73398a0e409c621b7336dfd5afde2d2f",
  16, "sonoff-th-elite", "SN-ESP32D0-THR3-01")` (uiid left as the donor's own,
  181; give it only if the firmware will not start without). 1.3.0 is one of
  the two versions readouts showed. **Fallback** if 1.3.0 does not start on
  the 1.0.2 dump's settings: the dump itself as the copy
  (`dataclasses.replace(DUMPS["sonoff-th-elite"], number=16)`, 1.0.2), said on
  the page; the firmware treats both models alike in both versions.
- Numbers 15 and 16 are free (1-14, 0xF0, 0xF1 used); 17 is left for xq7.20.
- Comment above each: what the copy is (the sibling's public flash and
  eWeLink's update, the board as this model's) and what it does not show (a
  real one's table, bootloader, factory data).

`board.py`: **no code change.** `HELD_LOW` is by kind key, so
`sonoff-pow-elite-20a` is not in it and GPIO23 idles high, the 320D's level;
the THR316D has no ID pin. Update the `HELD_LOW` comment (and the emulator
README's paragraph) to say the 20A's board leaves GPIO23 high, by not being
listed. Its meter: the template has no `Relay1`, so `Wiring.of` gives the
CSE7766 on GPIO16 with `Channel(None)`: a load always on (fine for a readout;
say so in the comment or page, not fixed here).

Making them: `.venv/bin/python tools/espressif/emulator/public_dump.py sonoff-pow-elite-20a`
(and `sonoff-th-elite-16a`). Test copies are deleted when the proof is done
(AGENTS.md); nothing of Sonoff's is committed.

## 3. The emulator proof (stage 5)

Per device, on a test VM, one emulator each (a classic ESP32 takes two cores),
**without `AUTOFLASH_NOT_READY_YET`** (with it the tool would take the kind
for a conversion, which is not what a person gets), each exit status read on
its own, emulators stopped by name after:

1. **Conversion refused**:
   `tools/espressif/emulator/unattended-test.sh --stub-cloud --fresh --device=12:34:56:e3:2d:0f --instance=N -- --firmware tasmota`
   (`:10` for the THR316D). Pass: non-zero exit; the run says "... is a
   SN-ESP32D0-POWR3-01, which this tool does not convert yet. Nothing was
   written"; no stage past the account's; the stub served no update
   (`state-N` logs); the device still answers as Sonoff's.
   Broken shows as: exit 0 / a conversion's stages / the sibling's name
   ("Sonoff POW Elite 16A") anywhere in the run.
2. **Readout in full, left on Sonoff's firmware**:
   `tools/espressif/emulator/unattended-test.sh --stub-cloud --fresh --readout --device=12:34:56:e3:2d:0f --instance=N`
   (readout sent to the API's own code beside the emulator, kept in
   `state-N/api/`). Pass, all of:
   - exit 0, the run's end screen says the readout was sent (API answered 201)
     and names the device "Sonoff POW Elite 20A", product `POWR320D`;
   - the stored readout is whole: every file `docs/readouts.md` lists for an
     Espressif device, the flash matching its own hash
     (`fault_verdicts.readout_problems(tar, "espressif") == []`, or the API
     store's check `readout_api_problems`), the manifest's `stage` whole, not
     first;
   - the flash read equals the test copy's flash but for what running changed
     (settings), the app slots byte for byte Sonoff's (compare the readout's
     app with `sonoff-backup/flash.bin`'s);
   - **after**: `detect.identify(<address>)` gives `sonoff`; `uart.log` shows
     Sonoff's start lines (`kind.sonoff_started`) after the bridge's; the stub
     shows the device registered again with its stock version (1.2.0 / 1.3.0);
     otadata selects Sonoff's slot;
   - for the 20A: the readout's recorded input pin levels have GPIO23 **high**
     (a POW Elite 16A copy's has it low): the board was the 320D's.
   Broken shows as: "first stage only" / `Nothing was read out` (kind not
   found or status not reading out), FAIL-READOUT problems, `identify` giving
   the bridge or nothing, no second registration at the stub, GPIO23 low.
3. **Stronger, if it runs without a prep** (the prover checks; `prep` itself
   converts, which these kinds do not): the fault suite's own scenario,
   `tools/espressif/emulator/fault_suite.py --device 12:34:56:e3:2d:0f --stub-cloud batch <file with sonoff>readout:start:none-unattended>`,
   whose verdict is PASS only for a whole readout taken by the API and the
   device back on Sonoff's firmware (docs/testing.md, "Readouts"). Optional
   more: `sonoff>readout:read:crash-*` ids for the way back after a cut.
4. Record what was seen on each page ("Where it stops") and in the commit
   message, as the S20's commit (63a0c889e) did.

The proof runs before `status.json` says `readout-wanted`? Either order works
in one unpushed commit per device; the status must not land without the proof
(adding-a-device: `not-supported` until its readout runs in the emulator).

## 4. Unit tests (each with how it fails)

`tests/autoflash/test_kinds.py`
- `for_account("POWR320D", POW model)` and `("THR316D", TH model)`: `None`
  among `ALL` (existing asserts stay), the new kind among `EVERY`, and with
  `ALL` patched to `EVERY` (the emulator's switch) still the new kind, never
  the sibling. Fails if a pattern is widened or `product_model_decides` dropped.
- Siblings unchanged: `POWR316D` -> `SONOFF_POW_ELITE`, `THR320D` ->
  `SONOFF_TH_ELITE`; `""` + either stock model -> `None` under `EVERY` too.
- Both are in `NOT_READY_YET`, `status is READOUT_WANTED`, `not converts`,
  `reads_out`. Fails if status.json makes one convert without the sibling
  safety below being revisited.
- Wiring: the 20A's template has no `Relay1` (224) anywhere and GPIO13 unset,
  its bistable pair on GPIO2/GPIO4; the 16A sibling's has Relay1 on GPIO13.
  The THR316D's has Relay1 on GPIO21 and no bistable pair; the THR320D's the
  pair on 19/22 and GPIO21 unset. Fails if a template is copied from the
  sibling.
- `NO_ESPHOME_YET` holds exactly the two keys (existing tests then check no
  `esphome.yaml`).
- `refusal("the device", "POWR320D", model)` text unchanged (still "does not
  convert yet").

`tests/autoflash/test_readout.py`
- A real-status test beside `test_a_kind_wanting_a_readout_is_read_in_full`:
  for each new kind, no status patch, `self.read(product, stock, wrapper,
  "ESP32D0WD")` sends the bridge; under another firmware name it sends
  nothing; `readout.reads_out(record(product, stock))` is True. Fails if the
  status regresses to not-supported or the kind leaves `EVERY`.
- A conversion's lookup (`kinds.for_account` default / `account` path) for the
  same record gives none: the run refuses.

`tests/espressif/test_flash_readout.py`: the `POWR320D` case still stops
(flash_readout looks among the kinds it converts); keep, adjust message check
if needed.

`tests/espressif/emulator/test_board.py`
- `Board("esp32", find_kind("sonoff-pow-elite-20a"))` has no `gpio_in`
  argument (GPIO23 left high); the 16A's still has `0xff7fffff`. Fails if the
  20A is added to `HELD_LOW`.
- `Wiring.of(20A)`: cse7766 on GPIO16, channel not switched by a relay.
- `inputs()` of each: button GPIO0.

`tests/espressif/emulator/test_public_dump.py`
- `recipe("sonoff-pow-elite-20a")` is the 16A's 1.2.0 recipe but for its
  number; `recipe("sonoff-th-elite-16a")` names the pinned 1.3.0 file and the
  TH Elite donor; every recipe's number (DUMPS, UPDATES, COPIES) is unique
  (extend the existing uniqueness test); each file/hash equals
  `public_copies.COPIES[key]` (values from the constants, not written again).

`tests/autoflash/routes/test_public_copies.py`: existing loop covers the new
entries; add that each new kind's entry is its sibling's.

`tests/repo/test_device_pages.py`: `EsphomePageTests` skip `NO_ESPHOME_YET`
kinds and assert they have no `esphome.md`; the rest (sections, rows, "Pins
from", Files bullets) holds the new pages as it is. `test_listed_devices`,
`test_device_status`, `test_firmware_names`, `test_site`, the report schema's
test and `test_example_addresses` fail until section 1's places agree: run
`python3 tests/run.py`, `python3 tools/repo/lint.py` on changed files, `npm
test` in `website/`.

## 5. Risks and open questions

**A 320D taken for a 316D** (GPIO13 driven, its latching relay never
switched, or a wrong template pulsing nothing): made impossible in layers.
1. Identification is by eWeLink's product model alone; `POWR316D` and
   `POWR320D` are exact patterns on kinds that both set
   `product_model_decides`, so the shared firmware name never picks either,
   and a device with no product model is refused (existing behaviour, now
   tested from both sides).
2. The 20A is its own kind with its own template (no `Relay1`): even with
   `AUTOFLASH_NOT_READY_YET` in the emulator it cannot be given the 16A's
   wiring; and its status does not convert.
3. There is no ESPHome config or pinned firmware for it to be sent.
4. Not in this change, worth an issue (open question 3): the installer logs
   input pin levels, so a POWR316D conversion could refuse where GPIO23 reads
   high (and a future 320D one where it reads low): a check independent of
   eWeLink's record.
Same for the TH pair: exact product patterns; the firmware gives no pin to
cross-check with, so eWeLink's product model is the only word.

**Other risks**
- The copies are the siblings' flashes: a real 320D's or THR316D's partition
  table, bootloader or factory data may differ. The bridge was proven on the
  sibling's layout only; `whole_readout` requires the kind's firmware name,
  and the pages must say plainly that the emulator shows the firmware and the
  tool's path, not the device. This is the same footing the issue sets
  ("on its sibling's firmware"); the user accepts it by the issue's wording,
  but see question 2.
- THR 1.3.0 may not start on the 1.0.2 dump's settings (fallback in section 2).
- THR 1.2.0 was not read (not public).
- Two kinds now share each `wrapper_model`: anything that looks a kind up by
  wrapper name alone gets the sibling (`build_vendor_ota`, chip check only:
  harmless). The builder greps for other `wrapper_model ==` look-ups.
- Website/API: new device keys in the report schema; a readout of these moves
  from first-stage to whole on the next release, so the API's "wanted" answer
  for whole readouts of `POWR320D`/`THR316D` should be checked in
  `website/api` tests (whether it keys on product model, nothing to change).

**POWR316 (xq7.20): covered cheaply.** Same pattern: a third kind
(`product=POWR316`, exact, so no overlap with `POWR316D`), Blakadder's
template (relay GPIO13, no display), `UPDATES["sonoff-powr316"]` =
the same 1.2.0 recipe with number 17, `public_copies` the same file, pages as
here. One thing to decide there: its board. Its relay is GPIO13, which the
firmware drives only with GPIO23 low, so its emulated board joins `HELD_LOW`
(an inference from the firmware and the template until a real one's readout
shows GPIO23). Not done in this change.

**Open questions for the user**
1. ESPHome for the new kinds: none yet (`NO_ESPHOME_YET`, recommended: least
   code, nothing unproven kept as if ready), or an `esphome.yaml` and
   `esphome.md` now as the M5s and NSPanel have (the sibling's config with the
   relay swapped, unbuilt and unpinned)?
2. Is "proven on the sibling's flash with this model's board" enough for
   `readout-wanted` on a real 320D/THR316D, whose own table and bootloader
   nobody has read? (First-stage readouts exist; they show versions only.)
   The alternative is to wait for a public dump, which may never come.
3. Should a conversion of a POWR316D also check GPIO23 (refuse on high)? A
   separate issue if wanted.
4. One commit per device (two issues), or one for both? Plan assumes two
   commits, the shared test changes (`EsphomePageTests` skip, the named 1.2.0
   recipe) in the first.

## Decisions (user and orchestrator, 2026-12-08)

1. Full kinds, as the S20's (the user's decision, for every Readout wanted kind in the epic): each gets its ESPHome config (devices/<key>/esphome.yaml), esphome.md, pins and built, pinned ESPHome firmware, as every other kind has, though the tool will not convert it yet. Not NO_ESPHOME_YET. Pins from public sources (ESPHome's device pages, Blakadder), each with its source; the POWR320D's latching relay is the two pulse pins (GPIO2 on, GPIO4 off), never both at once, as the TH Elite 20A's latching relay is done.
2. A proof on the sibling's flash is enough for readout-wanted; each page says that is what was run and that no real one's table or bootloader has been read.
3. One commit per device (plus shared plumbing in its own commit if needed).
4. The THR316D finding (the TH firmware drives both relays' pins, no board-ID pin) is confirmed by the builder from the firmware before it goes in docs/espressif-research.md and the page.
5. A POWR316D conversion refusing when GPIO23 reads high is out of scope here (proposed to the user as its own issue).

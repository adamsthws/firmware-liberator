# Plan: fw-liberator-xq7.10 - Dual R2 a full kind, Readout wanted

Same shape as the S26R2's plan (`/tmp/claude-1000/s/758343276732/scratchpad/plan-xq7.1.md`): one commit,
"Sonoff Dual R2: Readout wanted, its readout shown in the emulator on its own flash", no file the emulator
images' tag hashes touched (unless risk 2 bites). Branch `dualr2-readout`, a worktree of its own.

## What was found (9 December 2026; public files at FlashDumps commit 4d355660, read with the repo's own `esp8266_stores`, `esp8266_seal`, `flash.app_models`; nothing run in an emulator)

| Fact | Evidence |
|---|---|
| The group's 3.8.2 is public, both halves | `IoT/zOTAz/eWeLink/SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user1.bin` sha256 `5efdd3b3bb8f864ca143bf9970229d765a2e13476eca6c4df7ccd1e5a11b285c`, `..._user2.bin` sha256 `64db151caca566279af0f340abe0b56d4382f52d62c81359bc1e132a59bb32ce`. Both 456,884 bytes, `ea 04 00 01` / `ea 04 00 02`, name `PSF-B04-GL` only, `FWSWES-0485`, `3.8.2`, one `ca-17727.cer`, the stores' known key. 3.8.2 is what first-stage readouts showed |
| A Dual R2's whole flash is public | `IoT/ESP8266/ESP8285_WS-05H1-aka-Sonoff_Dual_R2.bin`, 1 MB, sha256 `b9affdf4bf92261f4bca15cf9411c8524e9491915917b4579dcfb30a992c6a14`. Boot header `e9 03 03 20` (DOUT, 1 MB map 2), first sector byte for byte the S26R2 dump's (boot.bin 1.7), the same sectors used, chip seal bound to flash id `5E 32 14` as the S26R2's. Factory record `device_model` `PSF-B04-GL`, **no `uiid` field**; settings hold a Wi-Fi name, no `userApikey` (not paired); user2 blank |
| That dump is on **3.4.1**, not 3.8.2 | Its user1 is byte for byte `eWeLink_Sonoff-4CH-Pro_(FWSWES-0485)_ESP8266_v3.4.1_user1.bin` (sha256 `dbd9ac4d...6ba7`, 447,300 bytes), which names no model string `flash.MODEL` finds. So at 3.4.1 a Dual R2 and a 4CH Pro ran one file |
| The group shares the build | Three public files and two dumps say `FWSWES-0485`: the Dual R2 dump (3.4.1, the "4CH Pro" file), the "Dual-R2-TwoGang" 3.8.2, and `IoT/ESP8266/Sonoff-2gang-RF-WS-EU-2C.bin` (sha256 `4ed6448c...a18b`), a 2-gang wall switch's flash on 3.5.1 naming `PSF-B04-GL`, factory `uiid` -1, flash id `51 40 14`. Not shown: that eWeLink offers a 4CH Pro R2/R3, TX2C or iFan02 these very 3.8.2 files (a held offer's hashes would say; question 3). No iFan02 or 4CH Pro R3 file is public by name |
| No second MCU | Tasmota's page: "the second microcontroller has been removed, both relays are now controlled directly by an ESP8285". The 3.8.2 app holds no STM32 or MCU string. (The 4CH Pro's 433 MHz side and the iFan02's fan are those children's to find out) |
| `flash.built` already takes the Dual R2 dump | Tried in memory: `built(dump, 3.8.2 user1, made_up(7))` anonymises and writes it (donor MAC, seal, stores all where it expects). Only `stub_device` fails, `KeyError('uiid')`: the record has no `uiid` |
| Pins: three sources agree | Tasmota 16.0.0 `tasmota_template.h`, module "Sonoff Dual R2 (ESP8285)": GPIO0 and GPIO9 user ("Button 0/1 on header"), GPIO1/3 user, GPIO5 relay 2, GPIO10 button on casing, GPIO12 relay 1, GPIO13 LED inverted. Blakadder `sonoff_dual_R2` at 30d9c9b1: `{"NAME":"Sonoff Dual R2","GPIO":[255,255,0,255,0,22,255,17,21,56,0,0,0],"FLAG":0,"BASE":39}`, the same. ESPHome devices `Sonoff-Dual-R2` at a0dbbccd (PCB 1.4): GPIO10 push button, GPIO0/9 header "button 0/1", GPIO12 relay 1, GPIO5 relay 2, GPIO13 blue LED; `board: esp01_1m`. In today's codes: `(1, 1, 0, 1, 0, 225, 1, 32, 224, 320, 0, 0, 0, 0)` |
| Tasmota base | The tool's template always says `"BASE": 1`. Tasmota treats base 39 specially in one place (`support_button_v4.ino`: single press relay 1, double press relay 2); base 1 with one button and two relays does the same unless SetOption11 is set. So BASE 1 is kept; the page says so |
| For the siblings | Blakadder: 4CH Pro (R2) and 4CHPROR3 `[17,255,255,255,23,22,18,19,21,56,20,24,0]` base 23; T2 TX 2CH `[17,255,255,255,0,22,18,0,21,56,0,0,0]` base 29; iFan02 `[17,255,0,255,23,22,18,19,21,56,20,24,0]` base 44. ESPHome has pages for the 4CH Pro R2, T1/T2/T3 and iFan02 |

## The kind (`tools/autoflash/kinds.py`)

```python
# The Dual R2, an ESP8285 with two relays (devices/sonoff-dualr2/): another build of Sonoff's 3.8.2
# (FWSWES-0485), whose firmware calls itself PSF-B04-GL, as four other devices' do ... Pins: Tasmota's
# own Sonoff Dual R2 module (tasmota_template.h), as Blakadder's template and ESPHome's page: ...
SONOFF_DUALR2 = replace(SONOFF_S20, key="sonoff-dualr2", name="Sonoff Dual R2", short="DUALR2",
                        product=re.compile(r"DUALR2"), stock_model="PSF-B04-GL", example_product_model="DUALR2",
                        tasmota_gpio=(1, 1, 0, 1, 0, 225, 1, 32, 224, 320, 0, 0, 0, 0))
```

Made from `SONOFF_S20`, not `SONOFF_S26R2`, so neither branch needs the other. Appended to `EVERY`.
`chip="esp8266"`, `layout="esp8266-1m"`, no wrapper, relay, no meter, `product_model_decides=True` (all
inherited): five products share `PSF-B04-GL`, only `DUALR2` is this kind; matched whole, no `not_products`.

## The test copy (`tools/espressif/emulator/esp8266/flash.py`)

Recommended (question 1): **the Dual R2's own flash with its own 3.8.2**, as the S26R2's copy is.

- Pins: `B04_FILE = "SONOFF_Dual-R2-TwoGang_(FWSWES-0485)_ESP8266_v3.8.2_user{}.bin"`, `B04_USER1`,
  `B04_USER2` (as `PSA_FILE`); `RELEASES["PSF-B04-GL"] = Release("3.8.2", B04_USER1, B04_USER2)`.
- `DUALR2_DONOR = Published("ESP8285_WS-05H1-aka-Sonoff_Dual_R2.bin", "b9affdf4...", ...)` and
  `DONORS = {"sonoff-dualr2": DUALR2_DONOR}`, `donor(kind)` = `DONORS.get(kind.key, DONOR)`; `main` fetches
  `donor(kind)` where `--device` is given. Its only user: the Dual R2 (and later siblings with no dump of
  their own, question 4). This is the "`DONORS` map by kind" the S26R2 plan left for later.
- `stub_device`: `factory.get("uiid", -1)`: a record written before the firmware kept a `uiid` (3.4.1's),
  -1 as the newer dumps hold. `with_stores` leaves the record as the device has it: a real Dual R2
  updated from 3.4.1 has none either.
- Docstrings (`flash.py`, `check.py`, `esp8266-emu.sh` header) name the new donor and model.

Fallback, if 3.8.2 does not start on that flash in the emulator: no `DONORS`, the S26R2's flash with the
PSF-B04-GL app over user1, as the S26's and SV's copies are (two pins and one `RELEASES` line, no other
code). The page then says the copy is an S26R2's flash, and why.

## Build order

1. Pins, `RELEASES`, donor, kind, unit tests (below).
2. **First emulator look, before any page is written** (one emulator, `esp8266-emu.sh` with
   `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-dualr2`): does 3.8.2 come online at the stub from the Dual
   R2's stores; then, on Sonoff's firmware, press GPIO10, GPIO0, GPIO9 and GPIO14 in turn and read
   `control outputs`: which of GPIO12, 5, 4, 15 each switches. Record it in `research.md`. It decides
   risk 1 and question 2.
3. `esphome.yaml`, built and pinned; pages; the whole check; findings recorded; stop the emulators.

## Every place it must appear (as the S26R2's list)

Code and data: `kinds.py` (kind, `EVERY`); `flash.py` (above); `devices/status.json` -> `readout-wanted`
beside the S26/SV, then `tools/repo/device_status.py`; `devices/listed.json` entry out, then
`tools/repo/report_schema.py`; `devices/sonoff-dualr2/esphome.yaml` (the S20's under its name: comment
`Sonoff-DUALR2`, project `liberator.sonoff-dualr2`, its `package_import_url`, `board: esp01_1m`, a second
`relay.yaml` include as the M5 2-gang's `relay_2`, relay GPIO12 and GPIO5, button GPIO10, LED GPIO13
inverted; header pins per question 2), then `.venv/bin/python tools/repo/update_firmware.py esphome
--device sonoff-dualr2` (artifacts, `firmware.json`, `SHA256SUMS`, `artifacts/README.md`), by hand
`.gitignore` and `NOTICES.md`; check the image's byte 2 is 03 (DOUT, which GPIO9/10 need).

Pages: `devices/sonoff-dualr2/README.md` rewritten as a kind's (badge; Where it stops; table: Chip ESP8285,
Firmware name none, Flash 1 MB, Stock model `PSF-B04-GL` shared with four, Product models `DUALR2`, relays,
LED, button, header pins, each with its source; Files, with the BASE 1 note), `esphome.md`, `research.md`
(the table above, the first look's findings, "In the emulator" dated, what is not known), listed in
`docs/device-research.md`; `README.md` row, `devices/README.md` (row into the kinds' table, out of the
listed one), `website/public/llms.txt` (by hand), `CHANGELOG.md`; `tools/espressif/emulator/esp8266/README.md`
(results row, donors), `docs/emulator.md` ("Its device", "One flash"), `docs/espressif-research.md` (the
FWSWES-0485 build for the group: the three files, the two dumps, 3.4.1 = the 4CH Pro file, flash ids, the
record without `uiid`, what the firmware does with each input). The four sibling pages need no edit
(their "Same firmware model as" lists are by key).

Not needed: `public_copies.COPIES`, a layout, `NOTHING_TO_RUN`, a CI job, a `tasmota_base` field.

## Unit tests (each seen to fail without its change; the build report says which)

- `tests/autoflash/test_kinds.py`: `DUALR2` + `PSF-B04-GL` (and + `""`, lower case) is `SONOFF_DUALR2`;
  `4CHPROR2`, `4CHPROR3`, `TX2C`, `IFAN02`, `""` and a made-up product on `PSF-B04-GL` are none; not in
  `READY`; it differs from the S20 only in its names, `stock_model` and `tasmota_gpio` (a row in the
  S26R2 plan's table if that has landed, else the existing S26/SV assertion's shape).
- `routes/esp8266/test_stock.py`: a `DUALR2` is turned down on a real run while not ready (as the S26R1's).
- `test_readout.py`, `test_readout_esp8266.py`: read whole as its own kind (the existing loops); not once
  its status no longer wants a readout.
- `tests/espressif/emulator/esp8266/test_flash.py`: `release(SONOFF_DUALR2)` is the B04 one; `donor(kind)`
  is the Dual R2's for it and `DONOR` for every other kind and for none; `--device sonoff-dualr2` fetches
  that donor and writes the B04 user1; `stub_device` of a flash whose record has no `uiid` gives -1 (and
  still the record's own where it has one); the pin list test gains the three new pins.
- `tests/espressif/emulator/esp8266/test_check.py`: the offer for the Dual R2 is the B04 release's two
  files; `board_inputs` gives button GPIO10 and `relay_pin` GPIO12 (from the kind, not written out).
- `tests/ewelink/stub_cloud/test_firmware.py`: `kind_of("PSF-B04-GL", "DUALR2")` is the kind.
- Must pass unedited: `test_emulator_check.py`, `test_esp8266_identity_room.py`, `test_listed_devices.py`,
  `test_device_status.py`, `test_report_schema.py`, `test_firmware_pins.py`, `test_device_pages.py`,
  `test_firmware_names.py`, `test_site.py`, `test_example_addresses.py`.

## The emulator proof

On a test VM, from the worktree (captures linked), two free instances (`docker ps` first), exit status
read on its own:

```sh
.venv/bin/python -I tools/repo/emulator_check.py sonoff-dualr2 --instances N,M
```

Readout first (`sonoff>readout`), then Tasmota and back on one emulator, ESPHome and back on the other
(the S26R2's decision 2: the whole check). Logs in `captures/emulation/device-check/sonoff-dualr2/`.
Passing: exit 0; the readout whole (1 MB, manifest product `DUALR2`, model `PSF-B04-GL`, 3.8.2, both
offered files at the pinned hashes); `websocket open` at the stub again unhelped; after a power cycle two
presses of GPIO10 each change GPIO12, on each firmware the ways end on.

| Broken | Seen |
|---|---|
| no `RELEASES` entry | "sonoff-dualr2: no Sonoff firmware published for its model, PSF-B04-GL" |
| a wrong pin (app or donor) | "... is not the file pinned here (its hash differs)" |
| kind missing from `EVERY` | `check.py` refuses the variable; `emulator_check.py` knows no such device |
| `uiid` not tolerated | `flash.py --stub-device` dies on the record (a traceback, `KeyError: 'uiid'`): the device step fails |
| stub product or pattern wrong | B1: "PSF-B04-GL, which this tool does not convert yet"; "read out as no kind, not sonoff-dualr2" |
| `stock_model` wrong | "the device's model is PSF-B04-GL, not the Sonoff Dual R2's ..." |
| button or relay 1 pin wrong for a firmware | "relay 1 stayed off with its button pressed (GPIO10)" |
| Sonoff's firmware not restarted after the readout | "not back online on Sonoff's firmware after the readout" |

The prover breaks one on purpose (the template's button on GPIO14, say), sees its line, undoes it.

## Shared for the PSF-B04-GL group, and per device

Shared, done here: the B04 release (two pins) in `RELEASES`; `DONORS`; the `uiid` tolerance; the
group's research in `docs/espressif-research.md`; the first look's map of inputs to outputs on 3.8.2.

Per device (xq7.11 TX2C, xq7.12 4CH Pro R3, 4CH Pro R2, xq7.13 iFan02), data and pages only: one
`replace(SONOFF_DUALR2, key=, name=, short=, product=, example_product_model=, tasmota_gpio=)` with its
pins' source; status and listed files; its own `esphome.yaml` built and pinned; its three pages and rows;
its check and research. Each child starts by settling what this one cannot: the TX2C whether the public
2-gang dump is its product (then its own `DONORS` entry, flash id `51 40 14`); the 4CH Pros their 433 MHz
side and whether R2 and R3 are one page or two; the iFan02 needs Tasmota base 44 (fan driver), so a
`tasmota_base` field on `Kind`, and may not be a plain relay kind at all.

## Not colliding with the S26R2 (xq7.1, `/home/adam/Git/wt-s26r2`, uncommitted so far)

Both append, at different lines: it adds `STOCK_FILE`/`STOCK_USER2` and the `PSF-B01-GL` entry, this the
`B04_*` pins, `DONORS` and the `PSF-B04-GL` entry; it adds `SONOFF_S26R2`, this `SONOFF_DUALR2`. Real
conflicts are only where both end one line: the `RELEASES` dict, `EVERY`, the flash pin-list test, the
kinds' tables in `README.md`/`devices/README.md`/`llms.txt`, `status.json`, `CHANGELOG.md`, `.gitignore`,
`NOTICES.md`, and `artifacts/firmware.json`/`SHA256SUMS`/`artifacts/README.md`. Whichever lands second
rebases, keeps both lines, and runs `update_firmware.py esphome --device <its key>` again rather than
merging the artifact files by hand (the image is rebuilt only if its inputs changed; else the pinned one
stands), then `device_status.py` and `report_schema.py` again. This plan does not touch the S26R2's
test changes (`OTHER` stand-ins, "every ESP8266 kind has a release"): if they have landed, add to them;
if not, the tests above stand alone and the S26R2's generalisation takes them in.

## Risks

1. **Sonoff's firmware may not switch relay 1 from the case button.** The check presses the template's
   Button1 (GPIO10) and reads relay 1 (GPIO12). On a 4CH, GPIO10 is button 3, and the one build serves
   all; how it tells a Dual R2 (the `uiid`, a pin, the cloud) is not known. If the first look shows
   GPIO10 does not switch GPIO12 on Sonoff's firmware, `check.relay_problem` needs the pin Sonoff's
   firmware follows for that kind (a small map in `check.py`, by kind, the template's Button1 otherwise),
   with what was seen in a comment. Not built unless seen.
2. **GPIO9/GPIO10 as inputs in bekensim** are untried (flash data pins on an ESP8266, free on an
   ESP8285 in DOUT). If the emulated chip does not pass them to the firmware, the fix is a bekensim
   patch: a new image everywhere. Stop and report rather than patch within this issue.
3. **3.8.2 on a record without `uiid`**, on 3.4.1's stores, may not start in the emulator (then the fallback).
4. The emulator shows the tool's path, not the pins, the two relays or the flash chip (`5E 32 14`,
   the emulator's Winbond instead). The page says so. One version seen (3.8.2); the dump's 3.4.1 untested.
5. GPIO0 is on the header: held low at power-on it starts the chip's loader, on any firmware. The page
   says it, as Tasmota's does.
6. Shared VMs and `main`: instance numbers and `docker ps` first; stop only this session's emulators.

## Questions for the user

1. Test copy: the Dual R2's own public flash (recommended: the device's own stores, 10 lines of
   `DONORS`) or the S26R2's flash with the B04 app, as the S26 and SV (no new code, less faithful)?
2. Header pins in ESPHome: Tasmota's module leaves BUTTON 0/1 (GPIO0, GPIO9) unassigned; ESPHome's page
   makes them toggle relay 1 and 2. Recommended: ESPHome gets them as its page has them (harmless
   unconnected, and what a wired-up one expects), the case button toggling relay 1; Tasmota keeps its
   own module, the page saying how to set them. Or both left free, alike?
3. Held offers: may the session compare, by hash only, the files eWeLink offered real `DUALR2`s (and any
   4CH Pro, TX2C, iFan02) with `5efdd3b3...` / `64db151c...`, recording only "the same" or "differs"?
4. Siblings with no dump of their own (4CH Pros, iFan02): run on the Dual R2's flash (same model,
   recommended) or the S26R2's default?

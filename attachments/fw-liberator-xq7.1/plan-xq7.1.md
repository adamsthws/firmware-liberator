# Plan: fw-liberator-xq7.1 - S26R2 a full kind, Readout wanted

Built on `s26-sv-readout` (worktree `/home/adam/Git/wt-s26-sv`, tip 1dc0b3f00), which lands first.
One commit, shaped as 2a5a32966 (the S26's): "Sonoff S26R2: Readout wanted, its readout shown in the
emulator on its own flash". No file the emulator images' tag hashes is touched.

## What was found (checked 8 December 2026, public files at FlashDumps commit 4d355660)

| Fact | Evidence |
|---|---|
| The donor `IoT/ESP8266/Sonoff_S26.bin` is an S26R2's whole flash on **3.5.1**, not 3.8.2 | user1 (0x1000): `ea` image naming `PSF-B01-GL`, `FWSW-0185`, `3.5.1`, with `ca-17727.cer`; user2 (0x81000) all 0xFF; factory record `device_model` `PSF-B01-GL`, `uiid` -1; settings hold a Wi-Fi name but no `userApikey` (not paired). Read with the repo's own `esp8266_stores`/`flash.app_models` |
| So "its own app as it is" does not match real devices | Readouts show S26R2s on 3.8.2. `esp8266/README.md` already records the dump ran 3.5.1 "waiting to be paired"; 3.5.1 was never run to the stub. Not worth making run: no real one seen is on it |
| Its own 3.8.2 is public, both halves | `IoT/zOTAz/eWeLink/SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin` sha256 `25fdaaf6fe8449f5fc501c0bf43901d3189ea0accd4473000e84f0380efe8126` (already pinned: `flash.STOCK_USER1`); `..._user2.bin` sha256 `a4dc4153c3c985e599ea05572585115179199bf2239d34792fd8efeead6e4360` (new pin). Both 452,612 bytes, name `PSF-B01-GL` only, `FWSW-0185`, `3.8.2` |
| The test copy `flash.py` builds with no `--device` is already the S26R2's own | Its boot.bin, stores, calibration, seal, with the 3.8.2 for its own model over user1; `with_stores` leaves `device_model` as it is. This is the first kind whose copy holds nothing of another device: only the app's version is newer than the dump's (as an update leaves it, though a real update from user1 would have gone to user2) |
| The helper already ran on it | `esp8266/README.md`: helper 5.0.0 sent to the S26R2's 3.8.2 starts from user2 and joins Wi-Fi (1 Dec 2026); the S20 check on it stopped only at B2, for the model name (`helper_steps.py:91`), which a kind with `stock_model="PSF-B01-GL"` passes |
| The group shares the build | The file's name says Basic R2 and S26. FlashDumps' `eWeLink_Sonoff_Basic_R2_ESP8285_1mb.bin` (sha256 `1f3db7210b9959206f35d1610e20062a00c1b924671db363b881c7744497a320`) is a Basic R2's whole flash: `FWSW-0185`, `PSF-B01-GL`, 3.7.6 in user1, user2 blank, first sector byte for byte the S26R2 dump's. `eWeLink_Sonoff-Touch-EUC1_(FWSW-0185)_ESP8266_v3.5.0_user1.bin` names `FWSW-0185` and `PSF-B01-GL` too. The app checks only the stored model against `PSF-B01-GL`, so one release serves the model. Not shown: that eWeLink offers a BASIC2, TX1C, G1, PS-16 or S55R1 this very file (their readouts' offered files would say) |
| Flash chip of a real one | Both dumps' chip seals bind JEDEC id `5E 32 14` (maker byte 0x5E, 1 MB), not the emulator's Winbond `EF 40 14`. Boot header `e9 03 03 20`: DOUT, 1 MB map 2, 40 MHz |
| Pins | Blakadder's "Sonoff S26 R2" (model S26R2), `{"NAME":"Sonoff S26R2","GPIO":[17,255,255,255,0,0,0,0,21,56,0,0,0],"FLAG":0,"BASE":8}` (https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_S26R2): button GPIO0, relay GPIO12, LED GPIO13 inverted, GPIO1-3 free, base Tasmota's Sonoff S2X module. In today's codes that is the S20's tuple exactly: `(32, 1, 1, 1, 0, 0, 0, 0, 224, 320, 0, 0, 0, 0)`. Tasmota's S26 page has an "S26 Release 2" section (tasmota/docs b52f59cd, already cited by the S26 page). ESPHome's device list has no S26R2 page; its S26 page gives the same three pins (esphome-devices a0dbbccd) |
| ESPHome flash mode | The S20's built image starts `e9 02 03 20`: DOUT already, which an ESP8285's inside flash needs. ESPHome's page for the Basic R2 uses `board: esp8285`; the S26 page `esp01_1m` with `board_flash_mode: dout` |

## The kind (`tools/autoflash/kinds.py`)

```python
# The S26R2 (devices/sonoff-s26r2/): an ESP8285 on another build of 3.8.2
# (FWSW-0185), whose firmware calls itself PSF-B01-GL ...
SONOFF_S26R2 = replace(SONOFF_S20, key="sonoff-s26r2", name="Sonoff S26R2", short="S26R2",
                       product=re.compile(r"S26R2"), stock_model="PSF-B01-GL", example_product_model="S26R2")
```

Added to `EVERY` after `SONOFF_SV`. What differs from the S20/S26:

- **`stock_model`** `PSF-B01-GL`: another build (FWSW-0185), which checks its chip seal only later, not at start.
- **`chip` stays `"esp8266"`.** It is the tool's chip key, not the part number: the installer reports it
  (`routes/esp8266/helper.py:108` refuses a mismatch), and `chips.of`, `board.TEMPLATE_GPIOS`,
  `cpu_load`, `emulator_cap` and the report schema's enum are keyed by it. The page's Chip row says
  ESP8285 (flash inside the chip, an ESP8266 core; `listed_devices.CHIP_FAMILIES` already counts it as one).
- **`product_model_decides=True`** (inherited): six other products share `PSF-B01-GL`, and `0185` is seen
  with it too; none is taken for an S26R2. No `not_products` needed: the pattern is matched whole.
- Same `layout` (`esp8266-1m`), `tasmota_gpio`, no wrapper, relay, no meter.
- `for_account` finds a kind by product first, whatever the firmware model: a product `S26R2` now always
  finds this kind, so tests that used `S26R2` as "a product no kind names" change (below).

## The test copy (`tools/espressif/emulator/esp8266/flash.py`)

- Pin user2: `STOCK_USER2` beside `STOCK_USER1` (one name pattern, as `PSA_FILE`).
- `RELEASES["PSF-B01-GL"] = Release("3.8.2", STOCK_USER1, STOCK_USER2)`.
- Nothing else: `--device sonoff-s26r2` then writes the same bytes as no `--device`, the stub's account
  names product `S26R2` (`--stub-device --device`), and `check.offer` offers it both halves.
- Docstrings (`flash.py`, `check.py`, `esp8266-emu.sh` header, `emulator_check.py`): the S26R2 is now a
  kind, and the donor is its own flash; drop "which no kind the tool knows has".

## Every place it must appear

Code and data:
1. `tools/autoflash/kinds.py`: the kind, `EVERY`; the S26's comment ("Not the S26R2 ...") points at it.
2. `tools/espressif/emulator/esp8266/flash.py`: pin and `RELEASES` (above).
3. `devices/status.json`: `sonoff-s26r2` to `readout-wanted`, moved up beside the S26/SV; run
   `tools/repo/device_status.py` (writes `devices/status/sonoff-s26r2.json`).
4. `devices/listed.json`: entry removed; run `tools/repo/report_schema.py` (`website/api/report-schema.json`).
5. `devices/sonoff-s26r2/esphome.yaml`: the S20's under its name (comment `Sonoff-S26R2`, project
   `liberator.sonoff-s26r2`, its own `package_import_url`), `board: esp01_1m` kept (question 1).
   Then `.venv/bin/python tools/repo/update_firmware.py esphome --device sonoff-s26r2`, which writes
   `artifacts/esphome-sonoff-s26r2-imprintable-2026.10.0-1.bin`, `artifacts/firmware.json`,
   `artifacts/SHA256SUMS`, `artifacts/README.md`; by hand `.gitignore` (the `!artifacts/...` line) and
   `NOTICES.md` (the ESP8266 list). Check the built image's byte 2 is 03 (DOUT).

Pages (laid out as the S26's in the branch; `test_device_pages`, `test_firmware_names` hold them):
6. `devices/sonoff-s26r2/README.md` rewritten: Status badge; Where it stops (readout safe and wanted;
   shown in the emulator on an S26R2's own public flash with its own 3.8.2, the dump itself having been
   on 3.5.1; no real one read out or converted); The device table (Chip ESP8285; Firmware name none;
   Flash 1 MB inside the chip, the dump's; Stock model `PSF-B01-GL`, shared with the six, product model
   decides; Product models `S26R2`; relay, LED, button with the Blakadder source); Files.
7. `devices/sonoff-s26r2/esphome.md` (as the S26's, pointing at the S20's layout).
8. `devices/sonoff-s26r2/research.md`: its firmware (the table's facts above: 3.5.1 in the dump, the two
   3.8.2 files and hashes, the flash id, DOUT header), "In the emulator" (the proof, dated), what is
   not known. Listed in `docs/device-research.md`.
9. `README.md` (row moves up among the kinds), `devices/README.md` (a row in the kinds' table; its row
   out of the listed table), `website/public/llms.txt` (line moved, "Readout wanted", written by hand;
   `test_site.py`), `devices/sonoff-s20/README.md` and `devices/sonoff-s26/README.md` (their mentions of
   the S26R2 link its page as a kind's), `CHANGELOG.md` (one line under the S26's).
10. Docs that say the S26R2 is no kind: `tools/espressif/emulator/esp8266/README.md` (lines ~102-112,
    the results table gets a row, "The check" section), `docs/emulator.md` (~1125 "Its device", ~1159
    "One flash"), `docs/espressif-research.md` (~1449-1476: the S26R2 a kind, user2 pinned, the dump's
    3.5.1, the Basic R2 dump and the Touch file as findings for the group), `docs/testing.md` if it
    names the ESP8266 kinds. The six other listed pages need no change: their "Same firmware model as"
    lists are by key, kinds included (`test_listed_devices`).

Not needed: `public_copies.COPIES` (only kinds with a wrapper), a layout, `NOTHING_TO_RUN`, a CI job
(`emulator_check.jobs` lists `READY` kinds only), `emulator_stats.MANUAL_DEVICES`.

## Unit tests

- `tests/autoflash/test_kinds.py`: `S26R2` + `PSF-B01-GL` (and + `""`, lower case) is `SONOFF_S26R2`
  among `EVERY`; `BASICR2`, `0185`, `""`, `OTHER` on `PSF-B01-GL` are none; the S26R2 is not ready
  (`READY`). Generalise "share all but their names with it" to a table of (kind, base, fields allowed to
  differ): the S26R2 from the S20 by the names and `stock_model` - the row each group member adds to.
  Drop `S26R2` from the PSA "none of them" list.
- Replace `S26R2` as the stand-in for "a product no kind names" with a made-up one only (`OTHER`), never
  another group member's, so xq7.2-7 do not touch these again: `test_kinds.py:59`,
  `routes/esp8266/test_stock.py:68,87`, `test_readout.py:1615`, `test_readout_esp8266.py:231-234`,
  `tests/espressif/test_flash_readout.py:68`, `tests/ewelink/stub_cloud/test_firmware.py:84`.
  `test_stock.py:68` ("turns down a model it does not convert") keeps `PSF-B01-GL` with product `OTHER`;
  add: an `S26R2` is turned down on a real run while its kind is not ready (as the S26R1's test).
- `test_readout.py`, `test_readout_esp8266.py`: the S26R2 on `PSF-B01-GL` is read whole as its own kind
  (add to the existing loops); not once its status no longer wants a readout.
- `tests/espressif/emulator/esp8266/test_flash.py`: every ESP8266 kind has a release
  (`flash.release(kind)` for each in `EVERY`, by `stock_model`, in place of the PSA-only loop);
  `--device sonoff-s26r2` writes exactly what no `--device` writes, and its stub device's model is
  `PSF-B01-GL`; the pin list test gains `STOCK_USER2`.
- `tests/ewelink/stub_cloud/test_firmware.py`: `kind_of("PSF-B01-GL", "S26R2")` is the kind.
- Already cover it by looping over ESP8266 kinds (no edit, must pass): `test_check.py` `DeviceTests`,
  `test_emulator_check.py`, `test_esp8266_identity_room.py`, `test_listed_devices.py` (fails while it is
  in both), `test_device_status.py`, `test_report_schema.py`, `test_firmware_pins.py`, `test_site.py`.
- Each new test must fail without its change: say in the build report which were seen to fail.

## The emulator proof

On a test VM, from the worktree (captures linked as the emulator suites need), two free instances:

```sh
.venv/bin/python -I tools/repo/emulator_check.py sonoff-s26r2 --instances N,M   # exit status read on its own
```

`check.py` then builds `flash-N.bin` with `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s26r2`, reads the
device out first (`sonoff>readout`), then Tasmota and back on one emulator, ESPHome and back on the
other. The issue is done on the readout way; the conversions are recorded as they went (question 2).
Readout way alone, as the S26's was: `fault_suite.check_way(N, ("sonoff>readout",), suite=check)` with
that variable set. Logs: `captures/emulation/device-check/sonoff-s26r2/check-sonoff-readout.log`.
Stop both emulators after (`docker stop` by exact name).

Passing means: exit 0; the readout kept whole (1 MB, hash the device's own, manifest product `S26R2`,
model `PSF-B01-GL`, 3.8.2, both offered files with the pinned hashes); the run recorded `sonoff-s26r2`;
`websocket open` at the stub again with no help; after a power cycle user1 starts and two button
presses (GPIO0) each change GPIO12.

How it fails when broken (each a line the check prints, not a hang):

| Broken | Seen |
|---|---|
| no `RELEASES` entry | `flash.py`: "sonoff-s26r2: no Sonoff firmware published for its model, PSF-B01-GL" at reset |
| wrong user2 pin | "... is not the file pinned here (its hash differs)" |
| kind missing from `EVERY` | `check.py` refuses `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE`; `emulator_check.py` knows no such device |
| product pattern or stub product wrong | B1 turns it down ("PSF-B01-GL, which this tool does not convert yet"); "read out as no kind, not sonoff-s26r2" |
| `stock_model` wrong | "the device's model is PSF-B01-GL, not the Sonoff S26R2's ..." (`helper_steps.py`) |
| installer left chosen, or the app not restarted | "not back online on Sonoff's firmware after the readout" |
| readout incomplete | "no readout kept" or `readout_problems`' lines |
| relay or button pin wrong for the firmware | "relay 1 stayed off with its button pressed (GPIO0)" |

The prover should break one on purpose (the stub's product, say) and see its line, then undo it.

## The shape for xq7.2-7 (BASIC2, BASICR2, TX1C, G1, PS-16, S55R1)

Shared, done once here: the `PSF-B01-GL` release (both pins) in `RELEASES`; the check by kind; the
route; the tests made to loop over ESP8266 kinds or to use `OTHER`; the research on FWSW-0185.

Per device, a checklist of data and pages only, no new code:
1. One `replace(SONOFF_S26R2, key=, name=, short=, product=, example_product_model=[, tasmota_gpio=])`
   line in `kinds.py`, with the pins' source in its comment, and its row in the test's table.
2. `status.json` + `device_status.py`; out of `listed.json` + `report_schema.py`.
3. `esphome.yaml` (the S26R2's under its name, own pins), built and pinned; `.gitignore`, `NOTICES.md`.
4. `README.md`, `esphome.md`, `research.md`; the README rows, `devices/README.md`, `llms.txt`,
   `device-research.md`, `CHANGELOG.md`.
5. The proof: `emulator_check.py <key>`, recorded in its `research.md`, which must say the copy is an
   S26R2's flash and app with the account naming its product, as the S26's page says of the S20's.

Optional later, where it earns its keep: xq7.3 (BASICR2) can run on its own public flash, with a
`DONORS` map by kind in `flash.py` (default the S26R2's); its dump is on 3.7.6, the 3.8.2 the same file.

## Risks

- **Pins for the rest of the group may not exist.** The rule is never to guess. Blakadder has the
  Basic R2 and the T1/TX line; BASIC2 ("how it differs is not known"), TX1C (no source lists the model),
  G1 (a GSM switch, chip not known), PS-16 and S55R1 need a checked source each, or cannot be full
  kinds as decided. Each child should start by finding one, and say so if there is none.
- **A real ESP8285 is not what the emulator runs**: flash chip `5E 32 14` against the emulated Winbond,
  DOUT only. The emulator shows the tool's path, not the flash chip. The pages must say it.
- **`S26R2` product with another firmware model** now finds this kind, and stops at the model check
  before anything is sent; covered by a test.
- **One version seen.** Real ones not on 3.8.2 (the dump was on 3.5.1) are untested; the readout takes
  whatever the route already does about versions, unchanged here.
- **Two ESPHome images per chip family grow `artifacts/`** by about 450 KB each, seven for the group.
- Other sessions share the VMs and `main`: check `docker ps` and instance numbers first.

## Questions for the user

1. ESPHome board: keep `esp01_1m` (the S20's proven layout, already DOUT; recommended) or `esp8285`?
2. Proof scope: the whole check (readout, then both conversions and back; recommended, as this copy is
   the device's own flash) or the readout way alone, as the S26 and SV were?
3. May the session compare the file eWeLink offered real S26R2s (held from first-stage readouts,
   private) with the two pinned hashes, and record only "the same" or "differs"? It decides whether the
   page says the offer was compared, as the S20's does.
4. Should the group's seven near-identical ESPHome images each be built and pinned, as decided for the
   epic, or is that worth revisiting now it is seven files of the same pins?

## Decisions (orchestrator, 2026-12-08)

1. ESPHome board: esp01_1m, as the S20's.
2. Proof: the whole emulator check (readout first, then both conversions and back), not the readout way alone.
3. Offers: compared by hash only. No S26R2 offer is held. A real TX1C on PSF-B01-GL 3.8.2 was offered exactly the two public FWSW-0185 files (user1 25fdaaf6...e8126, the pinned flash.STOCK_USER1; user2 a4dc4153...e4360): record on the S26R2 and TX1C pages and in docs/espressif-research.md that the TX1C's offer is the Basic R2/S26 file, byte for byte, so the PSF-B01-GL group shares one pin where its offer agrees.
4. Every kind is full (the user's decision): each of the seven gets its own built, pinned ESPHome image, near-identical or not.
5. Build on top of branch s26-sv-readout (its plumbing: check by kind, RELEASES, the readout way), rebasing onto main once it lands.

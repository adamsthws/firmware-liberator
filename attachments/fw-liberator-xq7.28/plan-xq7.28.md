# Plan: fw-liberator-xq7.28, the Orb Socket (WS01TPF-E / WS01TPE-E) as a kind, Readout wanted

Planner's output only: nothing changed, nothing run in an emulator, nothing written to bw.

## 1. What was found (2026-12-08)

### Pins: no public source. A full kind cannot be honest today.

- **OpenBeken's device list** (`OpenBekenIOT/webapp` `devices.json`, 932 entries, fetched today): no WS01 / Orb
  Socket. Its only Sonoff BK7238 entries are the S61STPF and the BASIC-1GS.
- **Blakadder, ESPHome devices, GitHub**: nothing for WS01TPF-E or WS01TPE-E (two web searches).
- **Elektroda**: one thread, `https://www.elektroda.com/rtvforum/topic4177701.html` ("[BK7238B] SONOFF Fusion Orb
  WS01TPE-E - UART flashing and OpenBeken support?"). By the search engine's summary it is a question: a teardown
  of the Type E, UART pads, no template. **Not read**: elektroda.com/.pl gave no answer from here (WebFetch and
  curl with a browser UA both timed out; web.archive.org is blocked for the fetch tool). The builder or the
  orchestrator must read it in a headless browser before the page says "no published pin map" of it; if it holds a
  template checked on hardware, section 2's option A applies instead.
- **What its firmware gives** (the private 1.0.4, read here, nothing committed):
  - Its app holds the same 6-byte block the S61's init passes to `bl0937b::open()`, byte for byte:
    `26 00 00 00 02 18` (WS01 app offset `0x127928`; S61 1.0.2 `0x1254b0`, S61 1.1.0 `0x12c2e4`). On the S61 that
    is SEL P24, CF1 on PWM channel 0 (P6), CF on channel 2 (P8)
    (`devices/sonoff-s61/research.md#how-sonoffs-firmware-reads-the-meter`). Not yet shown: that the WS01's init
    passes this block (one `xref.py`/`disasm.py` pass), so today it is a strong hint, not a reading.
  - The S61's own app also holds `outlet` and `relayLight`: the two are one source tree, which, as the S41's row
    already says, "does not make its pins the S61's".
  - Relay, button and LEDs: not read. Readable in principle: `key_add`'s pins and the `bk_gpio_output` callers by
    disassembly, and the relay by switching it through the stub in bekensim and watching which GPIO is written
    (beken-research.md, the button and GPIO notes near lines 1464-1615, did this for the S61).
- **Is that enough by the rule?** No. The rule (`docs/adding-a-device.md`, "Pins are never guessed") is "from a
  source that has checked them on a device". Firmware reading gives pin numbers Sonoff's code drives; it was used on
  the S61 only to agree with a hardware-checked template. Nobody has checked a WS01, and its relay switches 16 A in
  a wall box that has no easy serial recovery.

### Its update file: no public copy

- FlashDumps `IoT/zOTAz/eWeLink/`, at the pinned commit `4d35566` and at today's HEAD `cfef248`: BK7238 files for
  the BASIC-1GS, BASIC-1GSP, S41STPB, S61s, T6-3C and the door sensors only. No WS01 anywhere in the tree.
- So `public_copies.COPIES` cannot pin it, and `emulator_check.rebuilt_flash` (which fetches by `public_copies.fetch`)
  cannot make its flash in CI.
- The private file: `captures/research-2026-12-08/ws01.bin`, SHA-256
  `e24405ad2d1b154fc35063909020c91c458182c37085944fc9c9bf40daf596b9`, one record `FWSW-01-WS01-BK7238` 1.0.4, its
  RBL 834,432 bytes, its app 1,412,780 bytes on the `beken-4m` table.

## 2. Decision for the user (blocks the firmware half only)

| | What | Honest by the rule | Cost |
|---|---|---|---|
| **A** | A template checked on hardware turns up (the elektroda thread, once read) | yes | full kind as the Basic Gen5 |
| **B (recommended now)** | Kind with status `readout-wanted`, readout proven, **no OpenBeken/ESPHome built** until pins have a source. Page says so; the firmware-read pins go in its `research.md` as findings | yes | small; precedent: the NSPanel and M5 kinds have no firmware pinned |
| **C** | Full kind with pins read from Sonoff's firmware: finish the reading (meter block xref, relay by emulator trace, button and LEDs by disassembly), build and pin both firmwares, page and driver say "read from Sonoff's 1.0.4, checked on no device" | only if the rule is amended to admit Sonoff's own firmware as a source for a kind that does not convert; must not reach `testers-wanted` on it | a research step first; published images with unchecked 16 A relay wiring that someone could flash by hand |
| **D** | Ask in the elektroda thread / wait for a teardown | - | an outside post: the user's call |

Recommendation: build **B** now (it meets the issue's "Done when"), file C's reading as research, and let the
user choose C or wait. The rest of this plan is B; "if C" marks what C adds.

## 3. The kind

`SONOFF_WS01` in `tools/autoflash/kinds.py`, key `sonoff-ws01tpf-e` (the folder and status key stay), after
`SONOFF_BASIC_1GS`, in `EVERY`:

- `family="beken"`, `chip="bk7238"`, `ecosystem="ewelink"`, `name="Sonoff Orb Socket"`, `short="WS01"`.
- `product=re.compile(r"WS01TP[EF]-E")`: both of Sonoff's models, as the S61's `S61STP[A-Z]` takes regions not
  seen. Only WS01TPF-E has been seen in a readout; the page keeps "not known: whether the Type E reports the same".
  `example_product_model="WS01TPF-E"`.
- `stock_model="SN-BK7238-WS01-01"`, `wrapper_model="FWSW-01-WS01-BK7238"`, `layout="beken-4m"`,
  `tasmota_gpio=()`, `has_meter=True`, `has_relay=True`, `sensors=()`.
- `product_model_decides=False`: no other device is known to share the stock model. A Type E with other wiring
  would change that; a readout needs no wiring, and `readout.whole_readout` already asks for the firmware name.
- `openbeken_revert`: `""` under B (no OpenBeken of its own); `"AutoflashRevertToStock"` if C.
- `devices/status.json`: `readout-wanted`; run `tools/repo/device_status.py`.
- Leaves `devices/listed.json`; run `tools/repo/report_schema.py` (`website/api/report-schema.json`).

## 4. Every place it must appear (from how `sonoff-basic-1gs` is wired)

Always (B and C):
- `tools/autoflash/kinds.py`, `devices/status.json`, `devices/status/sonoff-ws01tpf-e.json` (generated),
  `devices/listed.json` (entry out), `website/api/report-schema.json` (generated).
- `tools/autoflash/routes/beken/images.py` `STOCK_SIZES["sonoff-ws01tpf-e"] = 834_432`
  (`test_images.StockSizeTests` wants every Beken kind).
- `tools/autoflash/routes/public_copies.py`: no entry is possible. Two tests then fail and must say the exception
  as the S20's is said: `tests/autoflash/routes/test_public_copies.py::test_every_kind_has_one_naming_its_firmware`
  and `test_images.py::test_each_beken_kind_has_a_size_known_for_its_public_copy`. Proposed: a named set in
  `public_copies.py`, `UNPUBLISHED = {"sonoff-ws01tpf-e"}` ("no public copy: its Sonoff firmware is the file
  eWeLink offers alone"), which the tests subtract, and a test that a key is never in both. Check
  `images.sonoff_file`/`stock_rbl` on a kind with no copy: `fetch` already raises `Unavailable("no public copy ...")`.
- `tools/repo/emulator_check.py`: `CHECKED` takes a Beken kind not ready; `rebuilt_flash` takes the official file
  from a new setting where the kind is `UNPUBLISHED` (section 5); `tests/repo/test_emulator_check.py` `runs_from`.
- `tools/beken/emulator/fault_suite.py`: the readout judged as the suite's device (section 5).
- Pages: `devices/sonoff-ws01tpf-e/README.md` rewritten to a Beken kind's layout (`test_device_pages.py`: status,
  `| Firmware name |` row, the Beken sections), `research.md` (firmware-read pins, sources searched, the file's
  facts) listed in `docs/device-research.md`; `devices/README.md` (out of the listed table, a row in "Not
  converted yet"); `README.md` table row moved to the kinds' part; `website/public/llms.txt` line ("Readout
  wanted"); `docs/beken-research.md` (the Orb Socket bullet and row); `docs/adding-a-device.md` candidates table
  (a row: pins none published, added for a readout only); `docs/readouts.md` if it names the Beken kinds read;
  `CHANGELOG.md` unreleased section.
- `tools/repo/listed_devices.py` `ON_KIND_PAGES`: nothing, as the pattern takes both models.
- `tests/autoflash/test_kinds.py`: told apart from the S61 and Basic Gen5.

Only if C (firmware): `devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c`, `esphome.yaml`, `esphome.md`;
`tools/repo/update_firmware.py` `BEKEN_BUILDS`; `artifacts/` (two `.rbl`, `firmware.json`, `SHA256SUMS`,
`README.md`), `.gitignore` un-ignore lines, `NOTICES.md`; `tools/beken/emulator/board.py` `WIRING` and
`tests/beken/emulator/test_board.py`; `tests/repo/test_esphome_shared.py` (the set using the shared BL0937);
`tools/beken/openbeken/README.md`; `docs/updating-firmware.md`; `website/scripts/sample-stats.mjs` only if every
kind is there. Under B, check `tests/repo/test_update_firmware.py` accepts a Beken kind with no build (the test
that "cannot tell how to build a device's firmware"): if it does not, it gets the same named exception.

## 5. The emulator proof: a full readout leaves it on Sonoff's firmware

How the Beken readout is proven today: `fault_suite.py`'s `readout_scenarios()` (`sonoff>readout`, no fault, sent
to the API beside the emulator; then each `READOUT_FAULTS` entry; `badimage`; `openbeken>readout`), judged by
`readout_scenario` → a whole `readout.tar` kept (`fault_verdicts.readout_problems`), the API's side
(`readout_api_problems`), and `sonoff_works` (power cycled, back online on the stub). The stub offers the device its
own stock app from the flash (`cloud_stub.offered`, named by the kind's `wrapper_model`), so the readout itself needs
no public copy; `readout.kind_of` looks in `EVERY`, so no `AUTOFLASH_NOT_READY_YET`.

What to build:
1. **The flash.** `emulator_check.rebuilt_flash(kind)`: for an `UNPUBLISHED` kind, read the file named by
   `AUTOFLASH_BEKEN_EMU_OFFICIAL`, refuse unless its SHA-256 is the pinned `e24405ad…` (a constant beside
   `UNPUBLISHED`; the hash is not Sonoff's content), and stop before anything starts without it, with one sentence,
   as the S20's `NO_APP` does. Output stays `captures/emulation/beken/rebuilt/sonoff-ws01tpf-e.bin`.
2. **The check.** `python -I tools/repo/emulator_check.py sonoff-ws01tpf-e`: `CHECKED` gains Beken kinds not ready
   (run by hand; `jobs()` stays `READY`, so no CI job and no `NOTHING_TO_RUN` entry). `fault_suite.check` runs, for
   a device whose `STATS_DEVICE.ready` is false, one way: `sonoff>readout` with no fault through
   `readout_scenario` (API on), in place of `CHECK_WAYS`. PASS only with a whole readout kept, the API's copy
   right, and the device back online on Sonoff's firmware after a power cycle.
3. **Judged as the device.** `fault_suite.py` lines 778, 2001, 2140 use `kinds.SONOFF_S61.example_product_model`;
   make them `STATS_DEVICE.example_product_model`, so the manifest's product is held to `WS01TPF-E`.
4. **The fault half.** Run the readout's fault scenarios (`READOUT_FAULTS`, `badimage`, `openbeken>readout`) with
   `AUTOFLASH_BEKEN_EMU_FLASH`/`_FLASH_DEVICE` set to the WS01's, on the VMs, one emulator per core, each
   stopped by name; record the verdicts on its page. `saved_starts.results` already keeps another device's results
   apart (`suite-sonoff-ws01tpf-e`).
5. **Its firmware lacks nothing the check leans on**: it has `uiActive` (beken-research.md line 65), as the S61.

How it fails when broken (the prover shows each once, then restores):
- Status left `not-supported`: the run reads only the first stage, no `readout.tar` → FAIL "no whole readout".
- `wrapper_model` wrong by a letter: `whole_readout` false (the learned name differs) → same FAIL.
- The revert broken (e.g. `revert_to_sonoff` skipped, or the stub offering none): the device stays on the readout
  OpenBeken, `sonoff_works` false → FAIL.
- Wrong official file: refused by hash before any emulator starts; no file: the `NO_APP`-style sentence, exit non-zero.
- If C: also `CHECK_WAYS` conversions under `AUTOFLASH_NOT_READY_YET` (beken-emu.sh must pass it to its computer,
  as esp8266-emu.sh does), which prove the images install and start on the S61's flash, not the pins.

## 6. Unit tests, and how each fails

- `test_kinds.py`: `for_account("WS01TPF-E", "SN-BK7238-WS01-01", EVERY)` and `"WS01TPE-E"` give the kind; by
  firmware name alone too; not the S61/Basic Gen5; `ALL` (no env) does not hold it, so a conversion is turned
  down with "does not convert yet". Fails if the pattern or `EVERY` lacks it, or the status converts.
- `readout` tests: `reads_out` true for its account record; `whole_readout` true only with the learned name
  `FWSW-01-WS01-BK7238`. Fails with status `not-supported` or another wrapper name.
- `test_listed_devices.py` / `test_report_schema.py`: fail while it is both listed and a kind, or the schema is stale.
- `test_device_status.py`, `test_device_pages.py`, `test_firmware_names.py`, `test_site.py`: fail on a page that
  says the status in words, lacks the firmware-name row, or an `llms.txt` line that disagrees.
- `test_public_copies.py` / `test_images.py`: every wrapper kind has a copy **or** is in `UNPUBLISHED`, never
  both; `STOCK_SIZES` covers it and fits the `ota` slot. Fails if the exception is dropped or widened silently.
- `test_emulator_check.py`: `main(["sonoff-ws01tpf-e"])` with the setting and a file of the pinned hash runs the
  Beken check with `AUTOFLASH_BEKEN_EMU_FLASH_DEVICE=sonoff-ws01tpf-e`; with no setting, or a file of another hash,
  exits non-zero before `subprocess.call`; `jobs(None)` has no job for it. Fails if it fetched from FlashDumps or
  took any file.
- `test_fault_suite.py`: `check` on a device not ready runs the readout way and never a conversion; the API
  verdict is asked for `STATS_DEVICE`'s product (fails if `S61STPF` is still passed for a WS01).
- If C: `test_board.py` (board = driver table = esphome.yaml), `test_update_firmware.py`, `test_esphome_shared.py`.

Run the suite in a throwaway detached worktree on a VM, exit status read on its own.

## 7. Risks

- **A real WS01 read out**: the readout OpenBeken drives no pin, so the socket's load is off for some minutes,
  and the device is in a wall box: a failed revert means taking it out of the wall for UART. The readout's warning
  is the same on every Beken device (`readout_beken.read`); consider a line for an in-wall one (a question below).
- **Proven on the S61's bootloader and settings only**: whether a real WS01 registers as `SN-BK7238-WS01-01`,
  and has 4 MB, is inferred from the file, as for the Basic Gen5.
- **Matter**: its `matter info` partitions are outside what the readout writes, but none has been read back from
  a real one.
- **No way back without eWeLink**: with no public copy, Sonoff's firmware comes only from eWeLink's offer (the
  readout needs it anyway and refuses without).
- **The private file** stays in `captures/`; tests never read it (mock the bytes and hash).
- **Type E** may differ in firmware name or wiring; the pattern admits it for a readout only.

## 8. Questions for the user

1. Pins: A/B/C/D above. Is a readout-wanted kind with no firmware (B) acceptable until a checked pin map exists,
   or should the rule admit pins read from Sonoff's own firmware (C)?
2. May the hash of the private 1.0.4 (`e24405ad…`) and its size be committed, the file itself staying private?
3. `WS01TP[EF]-E` for both models, or `WS01TPF-E` alone with the Type E named on the page (`ON_KIND_PAGES`)?
4. Should the file be offered to FlashDumps so it can be pinned like the others (an outside pull request, to go in
   `docs/upstream-contributions.md`)?
5. An extra warning line before a readout of an in-wall device?

## Decisions (user and orchestrator, 2026-12-08)

1. Pins (the user's decision, in order): read elektroda harder, then read the pins from the firmware; readout-only only if both fail. elektroda topic4177701 was read (headless Chromium): a teardown of a WS01TPE-E (PullScanner1, 1 Jul 2026, with photos) identifies the chip as a BK7238B (QFN20) and the RF board's test pads (3.3 V, GND, RX, TX, RX1, TX1, ANT; no CEN/BOOT/RST); divadiow (2 Jul 2026) says QFN20 T1/BK7238 is supported by OpenBeken, flashed by power-cycling during Easy Flasher's connect; p.kaczmarek2 (18 Aug 2026) suggests a full backup first. No pins, no template, nobody flashed one. So: option C. Read the relay, button, LEDs and the BL0937's SEL/CF/CF1 from Sonoff's 1.0.4 firmware by disassembly, and confirm each with a bekensim trace (the pin the firmware drives when the relay is switched through the stub, the pin whose level it reads as the button, the meter pins it configures). Record each pin with how it was read (address, trace line). docs/adding-a-device.md's rule that pins are never guessed gains: a pin read from the device's own firmware and confirmed by an emulator trace is a source (not a guess), said so on the page, and unproven on a real device.
2. Full kind: OpenBeken and ESPHome configs, pins and built, pinned firmware, as the S61 and Basic Gen5 have.
3. Update file: no public copy exists; follow the plan's UNPUBLISHED exception and AUTOFLASH_BEKEN_EMU_OFFICIAL pinned by SHA-256 (e24405ad...), the file kept private.

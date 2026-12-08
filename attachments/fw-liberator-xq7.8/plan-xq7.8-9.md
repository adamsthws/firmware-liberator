# Plan: S26 (and S26R1) and SV become Readout wanted (fw-liberator-xq7.8, xq7.9)

Planner's output only: nothing changed, nothing run in an emulator, nothing written to bw.
Worktree for the build: `/home/adam/Git/wt-s26-sv` (branch `s26-sv-readout`, at main's 52aac93ef, clean).

## 0. What I found (checked, not assumed)

1. **The "public S26 dump" is not an original S26's.** `captures/emulation/public-dumps/Sonoff_S26.bin`
   (SHA-256 `8ce784a3...9698`) is byte for byte the ESP8266 emulator's existing donor: `flash.DONOR` in
   `tools/espressif/emulator/esp8266/flash.py`, FlashDumps `IoT/ESP8266/Sonoff_S26.bin` at the commit
   `public_dump.COMMIT` pins (`4d3556605da2...`). Inside it: firmware model `PSF-B01-GL`, build `FWSW-0185`
   (the S26R2 / Basic R2 build); no `PSA-B01-GL`, no 3.8.2 (the donor ran 3.5.1). `docs/espressif-research.md`
   (near line 1449) already says so. So no whole dump of an original S26, S26R1 or SV is public
   (FlashDumps `IoT/ESP8266/` at the pin and at HEAD holds none).
2. **The S26R1's and SV's Sonoff app IS published, and it is the S20's, bit for bit.** FlashDumps, at the
   pinned commit, `IoT/zOTAz/eWeLink/` (already `public_dump.OTA_FIRMWARE`) holds
   `SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user1.bin` and `..._user2.bin`. I fetched both (read-only):
   - user1: 452,580 bytes, SHA-256 `2e6e185b74bb1653fff3c3d79b5125bf9198e342127115b77a8366753c562f8b`
   - user2: 452,580 bytes, SHA-256 `7014205935ab8f4e1c75263ee0d9e384684402daa35a1a54fc65395110c00d9c`
   - they name `PSA-B01-GL`, `ITA-GZ1-GL`, `FWSW-01`, and `cmp` says each is identical to the maintainers'
     S20 offer (`captures/ewelink-offers/S20-PSA-B01-GL-3.8.2/user1.bin`, `user2.bin`; `offer.json` records the
     same two hashes).
   Consequence: `AUTOFLASH_ESP8266_EMU_APP` is no longer needed by anyone, the S20 included: the app can be
   fetched by name and hash as `STOCK_USER1` is. Every "the S20's own 3.8.2 is not published" sentence
   (check.py, emulator_check.py, the emulator README, docs/emulator.md, docs/testing.md,
   devices/sonoff-s20/research.md, docs/espressif-research.md) is now stale.
   Not checked: that eWeLink offers an **original S26** this same file. The file's name covers S26R1 and SV;
   for the S26 it rests on first-stage readouts showing `PSA-B01-GL` 3.8.2 (see open question 2).
3. **The ESP8266 readout has no automated check today** (fw-liberator-5z2 is open, not started). The S20's
   readout was proven by hand on 1 December 2026 (`devices/sonoff-s20/research.md`, "A readout in the
   emulator"). `emulator_check.py sonoff-s20` (check.py's `CHECK_WAYS`) runs conversions only.
   `tools/espressif/emulator/unattended-test.sh --readout` is the ESP32 emulator's, not this one's.
4. **The tool side is already kind-neutral on the ESP8266**: `readout_esp8266.read` finds the kind with
   `kinds.for_account(..., among=kinds.EVERY)` and wants only `family == "esp8266"`; `readout.reads_out` goes by
   the kind's status; the installer (firmware/helper/esp8266) drives no GPIO; `images.LAYOUTS` has the one
   layout `esp8266-1m`. No tool code names `SONOFF_S20` outside kinds.py and `emulator_stats.MANUAL_DEVICES`.
5. **The stub cloud's product model** comes from the kind: `esp8266-emu.sh` passes
   `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=<kind key>` to `flash.py --stub-device FLASH --device KEY`, which sets the
   account record's `productModel` to `kind.example_product_model` (written once to the state's
   `stub-device.json`). Nothing in the flash holds a product model: the factory record names only the
   firmware model.
6. fw-liberator-xq7.1 (S26R2, "do it first, as the pattern") is open and unstarted, and does not block .8/.9;
   whichever lands first sets the pattern for a readout-wanted ESP8266 kind (open question 1).

## 1. The kinds

One route (family `esp8266`), one firmware, three kinds: the S20 as it is, plus `sonoff-s26` and `sonoff-sv`.
Separate kinds because each has its own page, status and (later) wiring, and a real-device report moves one
status alone.

- `SONOFF_S26`: `key="sonoff-s26"`, `name="Sonoff S26"`, `short="S26"`, `product=re.compile(r"S26(R1)?")`
  (`product_of` is a fullmatch, so `S26R2` stays unmatched: test it), `example_product_model="S26"`.
- `SONOFF_SV`: `key="sonoff-sv"`, `name="Sonoff SV"`, `short="SV"`, `product=re.compile(r"SV")`,
  `example_product_model="SV"`.
- Both: `family="esp8266"`, `chip="esp8266"`, `ecosystem="ewelink"`, `stock_model="PSA-B01-GL"`,
  `wrapper_model=""`, `layout="esp8266-1m"`, `has_meter=False`, `has_relay=True`, `sensors=()`,
  `product_model_decides=True` (three kinds share the name; a device with no product model matches none).
  Make them with `dataclasses.replace(SONOFF_S20, ...)` or a small maker like `_sonoff_m5`, so what the three
  share is written once.
- Appended to `EVERY` after `SONOFF_S20` (EVERY's order is the README table's and llms.txt's).
- Status `readout-wanted` in `devices/status.json`; entries removed from `devices/listed.json`.

**What a kind must give beyond that** (the tests hold every kind in `EVERY` to it; nothing is exempt today
except `tests/autoflash/test_kinds.py`'s empty `NO_ESPHOME_YET`):
- `tasmota_gpio` (may be `()`), and a README line `Pins from ...` (`test_device_pages`).
- README in the kind layout: `Status`, `Where it stops`, `The device` (table rows `Chip`, `Firmware name`,
  `Flash`, `Stock model` first), ..., `Files` with the six ESP8266 bullets.
- `esphome.md` (three fixed sections) and `esphome.yaml` unless in `NO_ESPHOME_YET`.

Two ways to meet it; **recommended: A for these two** (decision for the user, question 1):
- **A. Full kind, as the S20 and the M5s (not-ready kinds with configs kept, nothing built or pinned).**
  S26: Tasmota's own Sonoff S2X module, the S20's (`tasmota_gpio` equal to the S20's); SV: Tasmota's Sonoff SV
  module. The builder reads both from `tasmota_template.h` at the Tasmota release `artifacts/firmware.json`
  pins, never from memory, and the page says so. `esphome.yaml`/`esphome.md` copied from the S20's with the
  names (and the SV's pins) changed; no ESPHome build, no pin in firmware.json (`command_esphome_every` builds
  `kinds.READY` only). No new test machinery. Cost: an ESPHome config nobody has run for the SV.
- **B. Readout-only kind**: `tasmota_gpio=()`, key in `NO_ESPHOME_YET`, and `test_device_pages` taught a third
  layout (no `esphome.md`, shorter `Files`, no pins line). Less content per device, more test code once; it
  pays back only if the epic's ~20 later devices take it too.

**Every place the two must appear or change** (grep `sonoff-s20` to see the pattern):
- `tools/autoflash/kinds.py` (kinds, `EVERY`; the S20's comment on who shares its name).
- `devices/status.json`; then `python3 tools/repo/device_status.py` rewrites `devices/status/sonoff-s26.json`
  and `sonoff-sv.json`.
- `devices/listed.json` (two entries out).
- `devices/sonoff-s26/README.md`, `devices/sonoff-sv/README.md`: listed layout to kind layout. Keep what is
  sourced (S26 and S26R1 on one page, not known whether they differ; SV's chip taken from its firmware model).
  `Where it stops` says, as the S20's does, that a readout is safe and wanted, and exactly what the emulator
  showed and on what flash (section 2). Option A: `esphome.md`, `esphome.yaml` beside each.
- `devices/sonoff-s26/research.md`, `devices/sonoff-sv/research.md` (the emulator run, dated) and their lines
  in `docs/device-research.md` (a test fails until listed).
- `README.md`: both rows move from the listed part of the one table to the kinds' part, in `EVERY`'s order,
  in the kinds' row shape (`test_device_status.BadgeTests`).
- `devices/README.md`: rows in "Not converted yet" beside the S20's; out of the listed table.
- `devices/sonoff-s20/README.md` (Stock model row links the two pages) and any listed page whose
  "Same firmware model as" names them (none other shares `PSA-B01-GL`; the test recomputes it).
- `website/public/llms.txt`: both lines move up after the S20's, reworded as a kind's line
  (`tests/repo/test_site.py`'s `llms_device_line`: "Readout wanted. ...").
- `website/api/report-schema.json`: regenerate with `tools/repo/report_schema.py` (deviceNames, the `device`
  enum); then `npm test` in `website/`.
- `CHANGELOG.md`: one line in the unreleased section (S26, S26R1 and SV now Readout wanted), no version bump.
- Docs that go stale: `docs/espressif-research.md` ("Learning the firmware name" / the update path: the
  published `S26R1-SV` file and its identity with the S20's), `docs/emulator.md`, `docs/testing.md`,
  `tools/espressif/emulator/esp8266/README.md`, `devices/sonoff-s20/research.md`, `NOTICES.md` if it lists
  FlashDumps paths used (line 144 names only `IoT/ESP32`).
- No change needed: `tools/repo/github_settings.py` topics (`esp8266` stays out while not ready),
  `emulator_stats.MANUAL_DEVICES`, artifacts.

## 2. The emulator test copies

Both are built by `flash.py` at run time from two published files, nothing given by hand:
- **Donor**: `flash.DONOR` as today (the S26R2's whole 1 MB flash: boot_v1.7, stores, calibration, SDK
  parameters), identity made up per instance.
- **App**: a new pin beside `STOCK_USER1`, e.g.
  `PSA_USER1 = Published("SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user1.bin", "2e6e185b...2f8b",
  f"{public_dump.OTA_FIRMWARE}/SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user1.bin")`, and the app chosen by
  the firmware model of the device asked for: `APPS = {"PSF-B01-GL": STOCK_USER1, "PSA-B01-GL": PSA_USER1}`,
  `flash.py [--device KEY]` on the build path (as `--stub-device` already takes it), so
  `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s26 esp8266-emu.sh flash` builds it. `public_dump.fetched` caches
  it in the private `captures/emulation/public-dumps/`; nothing of Sonoff's is committed.
- **S26 and SV differ from each other, and from the S20's copy, only at the stub**: the flash bytes are the
  same; `stub-device.json`'s `productModel` is `S26` or `SV` (finding 5). For the S26 kind, run the readout
  once with `S26` (the example) - and state that `S26R1` rests on the unit test of the pattern, or add a
  second run with the product overridden if the builder finds a cheap way (not required).
- **Be plain about it on the pages**: the copy is Sonoff's own published 3.8.2 for the S26R1 and SV on an
  S26R2's flash (its boot.bin, stores and calibration), not a real S26's or SV's flash; an original S26 or SV
  flash has never been read.
- **Recommended first commit (own commit, decision 3): drop `AUTOFLASH_ESP8266_EMU_APP`.** With the pin, the
  S20's check fetches the same bytes: remove `APP_SETTING`/`NO_APP` from check.py, `--app` stays in flash.py
  only as a by-hand option (or goes), and the stale docs are fixed. This touches text in fw-liberator-uab,
  -5z2, -grh and the gate work in progress (fw-liberator-c0n keeps "one refusal case naming that setting"):
  the orchestrator tells those issues. If the user prefers not to touch the S20's check now, keep the setting
  as an override and only add the pin and `--device`.

## 3. The emulator proof

Build the clean readout as a way of the ESP8266 check, by kind, so `tools/repo/emulator_check.py sonoff-s26`
and `... sonoff-sv` are the proof (and `sonoff-s20` gains it). `emulator_check.CHECKED` already takes every
not-ready ESP8266 kind; `check_esp8266(kind, ...)` must pass the kind on (`check.py --device KEY`), and
check.py's `STATS_DEVICE`, `Instance.kind` and `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE` become the kind asked
for instead of the S20 constant.

- **Ways by kind**: the readout way (`sonoff>readout`) for every ESP8266 kind; the conversion `CHECK_WAYS`
  only for a kind with an ESPHome pinned in `artifacts/firmware.json` (the S20). So S26 and SV need one
  emulator each, the S20 three (or the readout way run after a conversion way's return to Sonoff's).
- **What the readout way does and judges** (this is fw-liberator-5z2's "minimum: one clean readout", built
  on the shared machinery, not a copy): `fault_suite.readout_scenario` with no fault through the shared
  `Instance` (`instance.tool("readout", log, api=...)`, i.e. `cli.py readout` unattended on the emulator's
  computer with `AUTOFLASH_NOT_READY_YET`), then:
  1. a whole `readout.tar` kept and scrubbed: `fault_verdicts.readout_problems(tar, "esp8266")`
     (`fault_suite.readout_problems` hard-codes `"beken"` today: make the family the suite's);
  2. the device on Sonoff's firmware after a power cycle, back online at the stub, not the installer:
     `fault_suite.sonoff_works`;
  3. names and networks through `Instance.name_problems` (DHCP name `ESP_` + MAC's last 3 bytes; the
     installer's `autoflash-recovery-XXXX`);
  4. the run recorded the kind asked for (`device_kind` is `sonoff-s26` / `sonoff-sv`), and the readout's
     manifest names product `S26` / `SV`;
  5. Sonoff's firmware still switches its relay from its button (`check.relay_problem`), where the kind gives
     pins (option A).
  The boot-choice scenario, the faults and the gate hook-up stay 5z2's and grh's: the orchestrator notes on
  5z2 what this delivered.
- **Commands** (on a test VM, from a throwaway worktree with `captures/` linked as the emulator suites need;
  each run's exit status read on its own; `docker ps` first, emulators stopped by exact name after):
  ```sh
  tools/repo/emulator_check.py sonoff-s26
  tools/repo/emulator_check.py sonoff-sv
  tools/repo/emulator_check.py sonoff-s20     # unchanged ways still pass, now with no app given
  ```
  By hand, if the way cannot be built in this topic (the S20's proof of 1 December, repeated per kind):
  ```sh
  AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s26 tools/espressif/emulator/esp8266/esp8266-emu.sh --instance N flash
  AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s26 tools/espressif/emulator/esp8266/esp8266-emu.sh --instance N --fresh device
  tools/espressif/emulator/esp8266/esp8266-emu.sh --instance N computer tools/autoflash/cli.py readout --unattended --env-file captures/tool.env
  ```
  then: `jump to run user1` and `websocket open` again in the stub's log after `power cycle`; the kept
  readout checked with `fault_verdicts.readout_problems`; the flash compared with the one before (only user2,
  0xFD000/0xFF000 and Sonoff's stores differ).
- **How the proof fails when broken** (the prover shows at least the first three):
  - status back to `not-supported` (or the kind removed): the tool reads only the first stage, no flash in
    `readout.tar`: `readout_problems` fails the way;
  - the stub's product `S26R2` (or none): no kind, refused, nothing sent: fails;
  - `readout_esp8266.restore` made to skip the restart (or `sonoff_next` to leave the installer's slot
    chosen): the device comes back as the installer, `sonoff_works` fails;
  - the scrub made to leave the MAC: `readout_problems` names it;
  - the app pin's hash changed: `public_dump.fetched` refuses before anything starts.

## 4. Unit tests, and how each fails when broken

- `tests/autoflash/test_kinds.py`:
  - `for_account("S26"|"S26R1"|"s26r1", "PSA-B01-GL", among=EVERY)` is the S26; `"SV"` the SV; `"S20"` still
    the S20; `"S26R2"`, `""` and `"OTHER"` with `PSA-B01-GL` give None (fails if a pattern is loosened to
    `S26.*`, or `product_model_decides` is dropped from any of the three: `""` would then match the first);
  - the existing `test_the_s20_is_told_from_the_others...` changes: S26, S26R1, SV now find their own kinds;
  - with real `ALL` (no `AUTOFLASH_NOT_READY_YET`), `for_account("S26", "PSA-B01-GL")` is None and
    `kinds.refusal` gives the ordinary "does not convert yet" sentence (`NotReadyYetTests` covers it per kind);
  - the three share layout, family and stock model from one definition (a `replace` of the S20).
- `tests/autoflash/test_readout.py`: `readout.reads_out` is true for an account record with product `S26`,
  `S26R1` or `SV` and model `PSA-B01-GL`, false with status patched to `NOT_SUPPORTED`
  (`mock.patch.dict(kinds.STATUSES, ...)`), false for `S26R2`/`PSF-B01-GL`.
- `tests/autoflash/test_readout_esp8266.py`: `read` records `device_kind` as the S26's / SV's key for those
  products, and aborts ("not set up as a device this tool converts on an ESP8266") for `S26R2`.
- `tests/espressif/emulator/esp8266/test_flash.py`: `--device sonoff-s26` picks `PSA_USER1`, no `--device`
  or a `PSF-B01-GL` kind picks `STOCK_USER1`; `--stub-device --device sonoff-sv` gives `productModel` `SV`;
  a built flash's factory record names `PSA-B01-GL` (with a made-up app, as the file's tests do now); the
  pins' names and hashes are the constants (no network in unit tests).
- `tests/espressif/emulator/esp8266/test_check.py`: the ways by kind (S26/SV: the readout way alone; S20:
  both conversions and the readout), `Instance.kind` and the env's `FLASH_DEVICE` follow `--device`; the
  `NO_APP` tests go if the setting goes.
- `tests/repo/test_emulator_check.py`: `check_esp8266` hands the kind's key to check.py; `sonoff-s26` and
  `sonoff-sv` are in `CHECKED`.
- `tests/repo/test_fault_verdicts.py` / the Beken suite's tests: `readout_problems` takes the suite's family
  (fails if `"beken"` stays hard-coded: an ESP8266 tar judged by the Beken layout).
- Already there, and they fail until every place in section 1 is done: `test_device_status`,
  `test_device_pages`, `test_listed_devices` (a kind may not stay in listed.json; no listed product may match a
  kind), `test_site` (llms.txt), `test_firmware_names`, `test_report_data`/the report schema's test,
  `test_held_words`, the device-research listing test, `test_example_addresses`.
- Run: `python3 tests/run.py`, `python3 tools/repo/lint.py <changed files>`, `npm test` in `website/`,
  `python3 tools/repo/oldest_python.py`; each commit tested in a `git worktree add --detach`.

Commits (each self-contained, signed, no attribution): (1) the published PSA-B01-GL app pinned, the app
setting dropped, stale docs fixed; (2) the ESP8266 check runs by kind and has a clean readout way;
(3) S26 and SV kinds, pages, status, with the emulator results recorded. (3) lands only after the proof ran.

## 5. Risks and questions for the user

1. **Full kind or readout-only kind (A or B above)?** It sets the pattern for xq7.1 and the epic's other
   ESP8266 devices. Recommended A here (the wiring is Tasmota's own modules, the S26's the S20's).
2. **Does eWeLink offer an original S26 the same file?** Only the user can look (maintainer's token):
   `python3 tools/repo/readouts.py offers S26` (and `S26R1`, `SV`): the user1/user2 SHA-256 should be
   `2e6e185b...` / `7014205...`. If an S26 was offered another build, the S26 needs its own app and S26/S26R1
   may need separate kinds. Not blocking the SV or S26R1.
3. **Drop `AUTOFLASH_ESP8266_EMU_APP` for the S20 too, now?** It simplifies uab, 5z2, grh and lets CI run the
   S20's check, but changes text those issues and the in-progress gate work (c0n) rely on.
4. **How thin the proof is, said plainly**: the S26's and SV's emulator run is the S20's flash and firmware
   with another product model at the stub; what it adds is that the tool finds the right kind and records it.
   No S26/SV boot.bin, flash chip or size map has been seen. On a real one the tool's own checks stand guard
   (boot.bin must be one `esp8266_boot.PROBE_TESTED` knows for the high link; `sonoff_next` or the readout
   stops with advice; the 1 MB size map alone) - the pages must say a real readout is the first on that
   hardware. The original S26 is an ESP8266 with a separate flash chip; a 4 MB one would report another size
   map and be refused, not misread (builder: confirm with a unit test of `layout_of`/the probe on size map 4).
5. **Overlap with fw-liberator-5z2**: section 3 builds its minimum clean readout. If the user wants 5z2
   built whole first, .8/.9 wait for it or take the by-hand proof.
6. **Shared machines**: other sessions' worktrees (`wt-esp32-siblings`, `wt-listing`) touch `kinds.py`,
   `status.json`, `listed.json`, README tables and llms.txt at the same time: expect rebases; land with
   `git merge --ff-only` after re-running the unit tests on the rebased tip.
7. The scrubbed ESP8266 readout copy does not start in the emulator (fw-liberator-uab): unchanged by this,
   and not part of this proof.

## Decisions (user and orchestrator, 2026-12-08)

1. Full kinds, as the S20's (the user's decision): each gets its ESPHome config, esphome.md, pins (from Tasmota's/ESPHome's public module definitions, each with its source) and built, pinned ESPHome firmware, as the S20 has.
2. The S20's AUTOFLASH_ESP8266_EMU_APP removal is its own issue (filed); this topic uses the public S26R1-SV file for its copies, and corrects the stale "not published" sentences in the docs it touches.
3. eWeLink's offers for an original S26 and the SV could not be compared: their first-stage readouts were already on 3.8.2 and held no offered file. The pages say the app run is the S26R1/SV file, and that an original S26's is assumed the same from its firmware model and version.
4. The proof is thin (the S20's firmware on an S26R2's flash): the pages say so.
5. One commit per device, plumbing (check.py by kind, the sonoff>readout way) in its own commit first.

# Plan: Sonoff RF Bridge 433 (RFBRIDGE433, PSF-BRA-GL) to Readout wanted

Issue fw-liberator-xq7.16. Worktree /home/adam/Git/wt-rfbridge433, branch rfbridge433, at 5fcc42338.
Written by the planner; nothing in the worktree, bw or any device was changed.

## 1. Result in one paragraph

Readout wanted is reachable, honestly, with pins that have a source (not inferred). A prototype
of the kind, run in the ESP8266 emulator on a test machine, passed the whole first way of the
check with exit status 0: read out, to Tasmota, back to Sonoff's firmware. Sonoff's 3.6.2 starts,
comes online and stays up with no radio chip answering. The tool's own code needs no change for a
device with no relay (`has_relay=False` already does it); only the emulator check and two unit
tests assume a relay. One new check step is proposed, for the radio chip's serial line. The
ESPHome way was not run by the planner (no image was built): it is the builder's first risk.

## 2. Evidence

### 2.1 The planner's emulator trials (s60vm2, tree `rfb-plan`, instance 1, 23 December 2026)

All on a prototype kind added to the remote tree only (section 9 has it), built on the S26R2's
public flash with FlashDumps' 3.6.2.

**Trial 1, Sonoff's 3.6.2 alone** (`esp8266-emu.sh flash --app`, `device`; about 4 minutes):

- boot.bin 1.7 started user1 once; SDK 2.2.0(e563851), compiled Jun 12 2019 17:11:05.
- It joined the home Wi-Fi, registered at the stub as `PSF-BRA-GL` `3.6.2`, 12 s after start.
- It reported `{"sledOnline": "on", "ssid", "bssid"}` and no `switch`: nothing of a relay.
- It then asked the stub `{"action": "query", "params": ["rfList"]}`: it asks eWeLink for its
  list of learnt remotes at each start. The stub answered with no list.
- 150 s more: one boot only, no restart, the serial log not grown. The serial log held no byte
  above 0x7f and no `AT+`: it sent the radio chip nothing while idle.
- Its outputs: `enabled=0x2020`, `high=0x0`: GPIO13 and GPIO5 driven, both low. GPIO13 low is the
  LED on (inverted), as the sources have it. GPIO5 driven low is unexplained (open question).
- A 0.3 s press on GPIO0 changed no output pin.

**Trial 2, the first way of the check** (prototype `check_way`, button step skipped; exit 0):

- `PASS sonoff>readout`: read out as `sonoff-rfbridge433`, readout kept whole, back online on
  Sonoff's firmware by itself, names as judged for every ESP8266 kind, the kept copy started on
  the chip it is sealed for.
- `PASS sonoff>tasmota`: converted, end-of-run checks passed with no relay, identity kept.
  Tasmota then said: `Module {"0": "Sonoff-RFBRIDGE433"}`, template BASE 25 with the kind's GPIO
  list, `SerialLog 0`, `Baudrate 19200`, `RfKey1 2` -> `"Start learning"`.
- Tasmota's serial output at each start: `HDW:` and `CFG:` lines, then `AA A7 55`, then nothing
  more of its own. So the bridge driver runs, and its serial log is off.
- `PASS tasmota>sonoff`: back on Sonoff's 3.6.2, online.
- The learn frame `AA A1 55` was in the serial log by the end (once), but not within 5 s of the
  command: see 2.2.

**Trial 3, what shows a frame in the serial log** (`sonoff>tasmota` again, exit 0): section 10.

### 2.2 The emulator and UART0 (read from the emulator's source at its pinned commit)

BekenEmulator 3afc3a6e, `src/esp/esp_backend.cpp` `flush_uart`, `src/esp/esp_uart.cpp`:

- The three UARTs' output is written to one stream, `serial.log`. Nothing says which UART a
  byte came from, and the baud rate is not modelled.
- Output is flushed only when a chunk ends in `\n`, or when the emulator writes a line of its
  own (`[WIFI] ...`). A frame with no newline after it waits in the buffer.
- Nothing is ever received: the control port has `gpio` and `outputs`, no UART input
  (`--uart1-rx` is given at start only, and `--tuyamcu` simulates a Tuya MCU, not this chip).
- So the emulator is a bridge whose radio chip is disconnected: the same as the board's switch
  set to OFF.

### 2.3 Sources (each pinned; research by a sub-agent, facts spot-checked by the planner)

Prefixes: TAS = arendst/Tasmota at v16.0.0. TD = tasmota/docs at dc2bfeba. BL =
blakadder/templates at 30d9c9b1. ED = esphome/esphome-devices at a0dbbccd. ESP = esphome/esphome
at 2026.10.0. EDOC = esphome/esphome-docs at 2026.10.0. SL = AlexxIT/SonoffLAN at 5f376c25.
SZ = szymor/sonoff-bridge433 at 309aa362. MM = mightymos/RF-Bridge-OB38S003 at af20e320.
FD = openshwprojects/FlashDumps at 4d355660 (the repository's `public_dump.COMMIT`).

**Pins**

- TAS `TEMPLATES.md` L1970: `{"NAME":"Sonoff Bridge","GPIO":[32,3200,1,3232,1,1,0,0,1,320,1,0,0,0],"FLAG":0,"BASE":25}`.
  Button1 GPIO0, serial TX GPIO1, serial RX GPIO3, LED GPIO13 inverted, GPIO2, 4, 5, 12, 14 free.
- TAS `tasmota/include/tasmota_template.h`: SONOFF_BRIDGE is index 24, BASE 25; GPIO1 and GPIO3
  "RF bridge control", GPIO13 "Blue Led (0 = On, 1 = Off)", GPIO0 "Button".
- BL `_templates/sonoff_RF_bridge`: the same pins in the old numbering, BASE 25. No R2 page. Its
  note: the product is discontinued, and sellers ship the white RFBridgeR2.
- ED `src/docs/devices/Sonoff-RF-Bridge/index.md`: LED GPIO13, button GPIO0; its YAML is for a
  board modified to use GPIO4 and GPIO5 directly, with no `uart` or `rf_bridge` (inference: not
  for an unmodified board). EDOC `components/rf_bridge.mdx` has the unmodified one: tx GPIO1,
  rx GPIO3, 19200, `logger: baud_rate: 0`.

**Tasmota's driver** (TAS `tasmota/tasmota_xdrv_driver/xdrv_06_snfbridge.ino`)

- It runs only on module SONOFF_BRIDGE (L559). A template on BASE 1 does not run it.
- `SetSerial(19200, 8N1)` at FUNC_PRE_INIT (L584), which sets the serial log to none
  (`support.ino` L2253-2259). `AA A7 55` at FUNC_INIT (L582). Learn `AA A1 55` (L371-373). Send
  `AA A5` + 9 bytes + `55`. Received: `A2` learn timed out, `A3` learnt, `A4` code received.
- It only writes; nothing waits for an answer. A learn with no answer ends after 60.1 s (L431).
- `USE_SONOFF_RF` is on in `tasmota.bin` (`my_user_config.h` L589) and off in lite
  (`tasmota_configurations.h`). The tool sets the template on the full build (F4), as the iFan02's.
- Before its settings load, Tasmota prints at 115200 on UART0 (`tasmota.ino` L459-468, L590).

**ESPHome's `rf_bridge`** (ESP `components/rf_bridge/`)

- Learn `AA A1 55`; send `AA A5` + sync, low, high, code + `55`. Parses A0, A2, A3, A4, A6, AB,
  B1, and answers `AA A0 55`. UART validated as 19200 8N1 with RX and TX. It saves nothing to
  the preferences. Advanced codes, raw and bucket sniffing need Portisch firmware.
- It sends nothing at start.

**Revisions**

- TD `devices/Sonoff-RF-Bridge-433.md`: "3 versions: the R1, R2 V1.0 and R2 V2.2. Users reported
  limited success flashing Tasmota to R2 V2.2."
- MM: R2 V1.0 (black box) has the EFM8BB1; R2 V2.2 (white box) an OB38S003, whose stock firmware
  "cannot be recovered because it has not been dumped" once erased. EDOC agrees on the chips.
- TD: the board's switch disconnects the radio chip from the ESP for flashing over the serial
  header; "ON" restores it. Portisch firmware goes onto the radio chip through GPIO4 and GPIO5
  wired to its C2 pins (the silkscreen on the R2 is swapped): the case must be opened.
- TD: on the R2, GPIO4 and GPIO5 go to the USB data lines.
- No source ties eWeLink's product model `RFBRIDGE433` to one revision. eWeLink's forum (unpinned,
  read through a summarising tool) lists "RF BridgeR2 / RF Bridge" on one model, PSF-BRA-GL.

**The radio chip's stock firmware**

- TD: one 24-bit protocol, "mostly just Sonoff devices"; fixed-code remotes (PT2260, PT2262,
  PT2264, EV1527); Tasmota learns up to 16 keys. `RfRaw` needs Portisch (TD `Commands.md` L719).
- SZ `docs/rf-protocol.md` (a third party's static analysis of a 3.6.2 flash, R2 V2.2): UART0
  at 19200; diagnostics on UART1; the ESP keeps 64 learnt codes in its own flash (0x7c000,
  0x7d000, selector 0x7e000), not in the radio chip.

**eWeLink**

- SL `core/devices.py` L276: uiid 28. SL `DEVICES.md` L38-39: `RFBridge` 3.5.0 and `RFBridge433`
  3.6.2, both uiid 28.
- Product `RFBRIDGE` on 1.1.0: no source found. The only 1.1.0 bridge in SL is the Zigbee
  `ZBBridge` (uiid 66), another device.

**Its firmware files**

- FD `IoT/zOTAz/eWeLink/SONOFF_RFBridge433_(FWRF-BG85)_ESP8266_v3.6.2_user1.bin` and `_user2.bin`,
  446452 bytes each. The planner fetched both: SHA-256 `498922fabfc2ab967d0be7ef9181da541c91a7d1b70f7f32b35418aab07b459f`
  and `a060be53c80e3f20078d1866c9b3f97c45f620ef7c2472b56138822f7fbe9599`, the files eWeLink
  offered. **So the release is public: nothing private is needed, and the held copies stay out.**
- No earlier RF bridge app and no whole RF bridge flash is in FD (its tree searched for bridge,
  rf, BRA, FWRF, BG85, 433). SZ holds a whole flash of an R2 V2.2 on 3.6.2, which its README says
  holds its owner's credentials.
- The app names itself `PSF-BRA-GL` and `FWRF-BG85`, and holds `sledOnline`, `rfList`,
  `capture`, `transmit`, `rfChl`, `AT+RF_VER?`, `AT+UIID?`, `AT+SETBAUD=`.

**Unread**: sonoff.tech's product page (HTTP 429). Not opened: Portisch's wiki, FCC filings,
Itead's pages. Tasmota discussion 13283 was read in part and is unpinned.

## 3. The questions, answered

**Does the serial line matter to the conversion?** No, as far as the emulator can show.

- The installer writes errors only, through the ROM's output, and reads nothing
  (`firmware/helper/esp8266/main/sdk_trims.c`, `sdkconfig.defaults` `CONFIG_LOG_DEFAULT_LEVEL_ERROR`).
- The ROM and boot.bin print on UART0 at every start of any firmware, Sonoff's included
  (trial 1's log starts with them). So the radio chip already gets text it cannot read at each
  power-on. Inference: a frame needs `AA` ... `55` at 19200, and text at 74880 or 115200 is noise.
- Tasmota lite, and the full build before F4 gives the template, log at 115200 on UART0, and
  read UART0 as commands. Inference: noise from the radio chip at the wrong baud rate makes no
  valid command, and every bridge flashed with Tasmota by wire ran so until its module was set.
  **Not shown: the emulator has no radio chip.**
- Once on the template, Tasmota is at 19200 with its serial log off (trial 2). ESPHome's config
  has `baud_rate: 0`.

**Does the board's switch matter to a conversion over the air?** No. It only connects the radio
chip to UART0. With it OFF, every firmware runs without a radio chip, which is what the emulator
is: Sonoff's 3.6.2 started, stayed online, took the installer and was read out and converted
there. With it OFF the remotes work on no firmware, Sonoff's included.

**What the check can prove without a radio chip**: that each firmware starts, that Tasmota is on
its bridge module at 19200 with its log off, and that Tasmota and ESPHome, asked to learn a
code, send `AA A1 55` on the serial output. Not: the pin, the baud rate (ESPHome validates it at
build), anything received, the LED, the button.

**What the owner loses or must know** (for the pages):

- Remotes learnt in eWeLink are not carried over: Tasmota and ESPHome learn their own.
- Going back from the tool's backup writes the whole flash, so the learnt codes Sonoff's
  firmware keeps in the ESP's flash (SZ) come back with it. Without a backup they are not
  written back; the device asks eWeLink for `rfList` at start (trial 1), and whether eWeLink
  then gives them back was not seen.
- With the stock radio firmware: fixed-code 24-bit remotes only; Tasmota has 16 keys; ESPHome
  gives the codes to Home Assistant. Rolling codes and other protocols need Portisch, which
  needs the case opened and wires: mentioned, not done by the tool.
- The R2 V2.2 has another radio chip (OB38S003); owners report limited success on Tasmota.
- The tool does not touch the radio chip.

**The product RFBRIDGE on 1.1.0**: not shown to be the same device. Keep the kind to
`RFBRIDGE433`, matched whole, with `product_model_decides`. An `RFBRIDGE` is then found as no
kind and turned down, as now.

**App size and room**

- Sonoff's app: 446452 bytes, 24588 under `flash.SLOT_LIMIT` (0x73000).
- The installer (296516 bytes) went in beside it and the whole flash was read (trial 2).
- ESPHome saves no entity: `esphome_saved_entities=0`, so the identity has the most room of any
  ESP8266 kind (`esp8266_identity.esphome_room(0)`).
- The ESPHome image's size is not known until it is built.

## 4. Every place that assumes a relay

Found by reading, and by running the unit tests (7890 tests) with the prototype kind in the
remote tree: only the two `test_esphome_shared` tests failed for want of a relay.

| Where | What it does | What a relay-less kind needs |
|---|---|---|
| `tools/autoflash/kinds.py:170` `has_relay` | already a field; every kind sets True | `has_relay=False` on the new kind. No new code |
| `tools/autoflash/report.py:819` `end_of_run_checks` | relay check only where `has_relay` | nothing: Tasmota and ESPHome still get their Release line |
| `tools/autoflash/report.py:323` `checks_apply` | a Checks line where there is a relay, sensors or a release | nothing: back on Sonoff's there is no Checks line, which `fault_verdicts.PASSING["sonoff"]` takes ("Not run") |
| `tools/autoflash/report.py:827` `wait_until_online` | waits for a relay state in eWeLink's record | nothing: called only from `check_ewelink_hardware` (L702), which a relay-less kind skips |
| `tools/ewelink/relay.py:228` `answers` | asks readings, else sets `sledOnline` as it was | nothing: 3.6.2 reports `sledOnline` (trial 1), and the way back passed (trial 2) |
| `tools/autoflash/detect.py:255` | ESPHome found by `/switch/Relay` or by its comment | nothing: its comment names the kind. Unproven until the ESPHome way runs |
| `tools/autoflash/routes/beken/arrived.py:246` | waits for the relay where it has one | nothing (Beken only, already gated) |
| `tools/beken/emulator/fault_suite.py:2726` `check_way` | presses the button where the board has one, for the relay to switch | **change**: only where `has_relay`. Else `emulator_check.Device.inputs_problem` fails ("relay 1 could not be read") |
| `tools/espressif/emulator/esp8266/check.py:216` `relay_pin`, `:258` `relay_problem` | the relay's pin from the template; `KeyError` with none | nothing once `check_way` does not call them |
| `tools/espressif/emulator/esp8266/check.py:176` `meter_demand` | nothing demanded of an ESP8266 kind | nothing |
| `tools/repo/fault_verdicts.py:269` `checks_problem` | judges the report's checks | nothing: passed in trial 2 on all three routes |
| `tests/repo/test_esphome_shared.py:168`, `:176` | every config has a relay with `relay.yaml` and a Countdown | **change**: held to the kind's `has_relay`; a kind without must include no `relay.yaml` |
| `tests/espressif/emulator/esp8266/test_flash.py:427` | its table of fetched files | add the new release's files |
| `devices/shared-esphome/relay.yaml` | each relay's settings | not included; the config says why beside its packages |
| `tools/autoflash/routes/update.py:223` | "A renamed relay reverts, which may switch it." | nothing now: said only on a conversion's update path, which a Readout wanted kind never reaches. Note it in the issue for when it wants testers |
| `tools/autoflash/report.py:515`, `output.py:74` | "Checking the relay..." | nothing: not said without a relay |
| `website/`, `README.md`, `devices/README.md` | no text assumes a relay; each row's words are the device's own | its rows say what it is |
| `esphome_saved_entities` (`kinds.py`) | default 2 | 0, which `tests/repo/test_esp8266_identity_room.py` counts |

Not relay, but the same kind of gap: `tools/espressif/emulator/fault_suite.py` `OFF_THE_PATH`
(about L5040) needs an entry for any new `Kind` field, or its test fails.

## 5. The smallest design

1. **The kind**, made from the S20's:

   ```python
   TASMOTA_BASIC, TASMOTA_4CHPRO, TASMOTA_BRIDGE, TASMOTA_IFAN02 = 1, 23, 25, 44

   SONOFF_RFBRIDGE433 = replace(SONOFF_S20, key="sonoff-rfbridge433", name="Sonoff RF Bridge 433",
                                short="RFBRIDGE433", product=re.compile(r"RFBRIDGE433"),
                                stock_model="PSF-BRA-GL", example_product_model="RFBRIDGE433",
                                tasmota_gpio=(32, 3200, 1, 3232, 1, 1, 0, 0, 1, 320, 1, 0, 0, 0),
                                tasmota_base=TASMOTA_BRIDGE, has_relay=False, esphome_saved_entities=0,
                                serial_radio=True)
   ```

2. **One new field, `Kind.serial_radio: bool = False`**: whether a second chip on its serial
   line sends and learns its radio codes. Only the emulator's check asks, as `fan_speeds`.
   The alternative, no field and the check keyed on `tasmota_base == TASMOTA_BRIDGE`, is less
   code but hides a rule in a comparison; the field is recommended.

3. **The check**, as the fan's step was added (a38b61e75):
   - `check_way`: the button step only where the kind has a relay.
   - A radio step where `kind.serial_radio and ends_on in suite.RADIO_FIRMWARES`:
     `suite.radio_problem(instance, ends_on)`. The device is asked to learn a code (Tasmota
     `RfKey1 2`, which must answer "Start learning"; ESPHome `POST /button/Learn/press`), and
     the bytes new in `serial.log` must hold `AA A1 55`.
   - The frame has no newline, so the emulator holds it back (2.2) until a line of its own:
     the step switches the home access point off to see it, then on, and restarts the device
     (section 10, seen on Tasmota).
   - `RADIO_FIRMWARES = ("tasmota", "esphome")` in `esp8266/check.py`; `()` in the Beken suite.
     Sonoff's firmware has no page to ask through, so nothing is asked of it.
   - On Sonoff's firmware a relay-less kind has no step after its start: it must come online,
     which `instance.start` already holds it to.

4. **Its ESPHome** (`devices/sonoff-rfbridge433/esphome.yaml`): the S20's without the relay, with

   - `uart:` tx GPIO1, rx GPIO3, 19200; `logger: baud_rate: 0`, with why (the radio chip);
   - `rf_bridge:` with `on_code_received` sending Home Assistant the event
     `esphome.rf_code_received` (sync, low, high, code), as EDOC's example;
   - `api: actions:` `send_rf_code` and `learn`, as EDOC's example (they merge with base.yaml's);
   - `button:` a template button named `Learn` (`rf_bridge.learn`), for an owner with no Home
     Assistant, and what the check presses;
   - `binary_sensor:` `Button` on GPIO0 (pull-up, inverted), shown, doing nothing by itself;
   - `status_led:` GPIO13 inverted; `board: esp01_1m`, `restore_from_flash: true` kept as every
     ESP8266 config has it, its comment saying nothing is saved here;
   - packages `base` and `wifi` only, and beside them why no `relay.yaml`.

5. **Its test copy**: the default donor, the S26R2's public flash, with `RELEASES["PSF-BRA-GL"]`
   = 3.6.2, the two FlashDumps files. No `DONORS` entry.

6. **No change** to `tools/autoflash/` beyond `kinds.py`, to the emulator image's inputs, or to
   the website's code.

## 6. The changes, in build order

### Commit 1: "Emulator check: a device with no relay has no button step, and one with a radio chip on its serial line is asked to learn a code"

`Changelog: none`. No device uses it yet; the tests carry it, as a38b61e75's did.

| File | Change |
|---|---|
| `tools/autoflash/kinds.py` | `serial_radio` field with its comment |
| `tools/espressif/emulator/fault_suite.py` | `OFF_THE_PATH["serial_radio"]`: the emulator check's alone |
| `tools/beken/emulator/fault_suite.py` | `check_way`: button step gated on `has_relay`; the radio step; docstring. `RADIO_FIRMWARES = ()` |
| `tools/espressif/emulator/esp8266/check.py` | `RADIO_FIRMWARES`, `radio_problem`; docstring |
| `tools/repo/emulator_check.py` | `Device.learn` and `Device.radio_problem`, `RADIO_LEARN = bytes.fromhex("aaa155")` with its two sources; the module docstring |
| `tests/repo/test_emulator_check.py` | the frame found; none sent; another frame sent; the request unanswered then answered, never answered, an HTTP error; Tasmota not answering "Start learning" |
| `tests/espressif/emulator/esp8266/test_check.py` | `radio_problem` reads the instance's serial log from where it was |
| `tests/beken/emulator/test_fault_suite.py` | `check_way`: no button step without a relay; the radio step run on its firmwares only; a way failing on it; the Beken suite has none |
| `tests/autoflash/test_kinds.py` | no Beken or ESP32 kind has `serial_radio`; a kind with it has no relay step to lose (as the fan's tests) |
| `docs/emulator.md`, `tools/espressif/emulator/esp8266/README.md` | the step, and that a frame is the firmware's word, not a radio chip's |

### Commit 2: "Sonoff RF Bridge 433: Readout wanted, its Tasmota on the Sonoff Bridge module, its check run in the emulator on 3.6.2"

Follow 5fcc42338 (the MINI) file for file. In order:

1. `tools/autoflash/kinds.py`: `TASMOTA_BRIDGE`, the kind with its comment (sources, no relay,
   the radio chip left alone), `EVERY`.
2. `tools/espressif/emulator/esp8266/flash.py`: `BRA_FILE`, `BRA_USER1`, `BRA_USER2`, `RELEASES`.
3. `devices/sonoff-rfbridge433/esphome.yaml`, whole, comments final, before building.
4. `.venv/bin/python tools/repo/update_firmware.py esphome 2026.10.0 --device sonoff-rfbridge433`
   on a test machine, then `update_firmware.py inputs`: `artifacts/` (the image,
   `firmware.json`, `SHA256SUMS`, `README.md`), `.gitignore`, `NOTICES.md`.
5. `devices/status.json` to `readout-wanted`; `python3 tools/repo/device_status.py`.
6. `devices/listed.json`: its entry out; `tools/repo/report_schema.py` again
   (`website/api/report-schema.json`).
7. The check, on a test machine (section 7), then the mutations.
8. Pages: `devices/sonoff-rfbridge433/README.md` (status, where it stops, the device, its pins
   and their sources, what an owner should know from section 3), `esphome.md`, `research.md`
   (sections 2 and 3, the trials, the open questions); `devices/README.md` and `README.md` rows;
   `website/public/llms.txt`; `docs/device-research.md`; `docs/espressif-research.md` (the
   build FWRF-BG85, what it reports, `rfList`); the emulator README's row per run;
   `docs/adding-a-device.md` where it says what a second chip needs; `CHANGELOG.md`.
9. Tests:
   - `tests/autoflash/test_kinds.py`: made from the S20 changing only `stock_model`,
     `tasmota_gpio`, `tasmota_base`, `has_relay`, `esphome_saved_entities`, `serial_radio`; its
     template held to TEMPLATES.md's line whole but for its name; `RFBRIDGE`, `RF_BRIDGE`,
     `RFBRIDGE433R2`, `RFBRIDGE-U`, `ZBBRIDGE` and an empty product are not taken for it; its
     config reads tx GPIO1, rx GPIO3, 19200, `baud_rate: 0`, the LED and button on the
     template's pins, and a button named as `Device.learn` asks for.
   - `tests/repo/test_esphome_shared.py`: the two relay tests held to `has_relay`; a config of a
     kind without one includes no `relay.yaml`.
   - The lists a new ESP8266 kind joins, as the MINI's commit: `tests/autoflash/routes/esp8266/test_stock.py`,
     `tests/autoflash/test_readout.py`, `test_readout_esp8266.py`,
     `tests/espressif/emulator/esp8266/test_check.py` (its inputs: one button, no switch; no
     relay pin asked), `test_flash.py` (the release's files), `tests/espressif/test_flash_readout.py`,
     `tests/ewelink/stub_cloud/test_firmware.py`.
   - `tests/autoflash/test_output.py` L1422 already covers a report with no relay.

## 7. What proves it

- Unit tests and lint, on a test machine (`remote_tree.py HOST run NAME -- .venv/bin/python tests/run.py`),
  each commit in a throwaway detached worktree; the exit status read on its own.
- `emulator_check.py sonoff-rfbridge433` through `remote_tree.py`, no `--instances`: exit 0,
  and these results: read out first, to Tasmota and back, to ESPHome and back (five routes),
  the radio step on Tasmota and on ESPHome (two). No button result on any firmware.
- **Mutations, each once, in a copy** (recorded in its research):
  1. The kind's template on `TASMOTA_BASIC`: the Tasmota way must fail at the radio step
     (`RfKey1` unknown, no frame). Planner's evidence that the unmutated form differs: on BASE
     25 Tasmota answered "Start learning" and sent `AA A7 55` at start.
  2. `RADIO_LEARN` changed to `AA A6 55`: both ways must fail at the radio step.
  3. Unit level: `check_way` with a relay-less kind and the button step forced must fail, which
     the planner's first reading of the code predicts ("relay 1 could not be read").
- No second run on an earlier app: none is published.

## 8. What stays unproven

- Anything with a radio chip: a code learnt, sent or received on any firmware; that noise on
  the line harms neither side; the pin and the baud rate on the wire.
- The R1, R2 V1.0 and R2 V2.2 apart, and which of them eWeLink calls `RFBRIDGE433`.
- Versions 3.5.0, 3.6.0 and 3.6.1, and the product `RFBRIDGE` on 1.1.0.
- The button and the LED on every firmware.
- Whether eWeLink gives the learnt remotes back to a device restored without its backup.
- Why Sonoff's firmware drives GPIO5 low.
- A real bridge's uiid (28 by SonoffLAN): the stub gives -1, as for other kinds on this donor.
- Until the builder runs it: the ESPHome way (its image's size, its detection by comment, the
  identity kept with no saved entity).

## 9. The prototype (remote tree only, removed)

`s60vm2:~/autoflash-trees/rfb-plan`, sent from the branch, then changed in place: the kind as in
section 5 without `serial_radio`, `RELEASES`, status and listed entries, a rough `esphome.yaml`
(never built), and `check_way` with the button step skipped and notes printed. The planner
removed the tree (`remote_tree.py remove --no-fetch`; no container or network of it is left); the
builder starts from the branch. Its logs were not kept: the builder's own check replaces them.

## 10. Trial 3: what shows a frame in the serial log

Run on Tasmota after `sonoff>tasmota` passed (exit 0, instance 1). `RfKey1 2` answered "Start
learning", then the bytes new in `serial.log`:

| After | New bytes |
|---|---|
| 4 s | none |
| `control outputs` (answered `high=0x2000 enabled=0x2000`: the LED's pin alone, off) | none |
| `esp8266-emu.sh router off` | `[device] the home Wi-Fi is off`, `AA A1 55`, `[WIFI] home-wifi off the air` |
| `router on`, 30 s | the supervisor's and emulator's lines, nothing of the device's |

- **The frame shows as soon as the home access point goes off the air**: the emulator's own
  line flushes it. No image change is needed for the step.
- **Tasmota did not join again**: 150 s after the access point came back, no station had
  associated, and Tasmota did not answer. The cause was not looked into.
- So the step is: ask to learn; `router off`; read the frame (within a few seconds); `router on`;
  then switch the device off and on and wait for it as `check_way` does between routes
  (`instance.stop()`, `instance.start(ends_on)`), before the way goes on. About a minute more
  for each of the two firmwares.
- The builder checks the same on ESPHome, whose station may join again by itself; the restart
  is kept for both, so the two are checked alike.
- The step belongs after the button step's place and before the next route, and its `router`
  calls go through the instance's own script (`Instance.sh("router", ...)`).

## 11. Decisions that are the maintainer's

| # | Decision | Recommendation | By default |
|---|---|---|---|
| 1 | Does the kind take the product `RFBRIDGE` (1.1.0) too? | No: nothing shows it is this device, and no 1.x app is published to run | `RFBRIDGE433` only; `RFBRIDGE` named on its page as not taken |
| 2 | A page in `devices/listed.json` for `RFBRIDGE` | Yes, but as its own small change by the coordinating session, not in this work | none added here |
| 3 | The new `Kind.serial_radio` field and radio step, or only skip the button | The field and step: without it the check shows nothing of what the device is for | field and step |
| 4 | Use SZ's whole R2 V2.2 flash as the test copy's donor | No: it holds its owner's credentials by its own README, and is outside FlashDumps | the S26R2's flash |
| 5 | Patch the emulator to flush UART bytes as written (the step then needs no access-point switch and no restart), or to feed UART0 so a received code can be checked: a new image everywhere | Not now: the step works without it (section 10). Worth an issue of its own if a second device with a serial chip comes | no image change |
| 6 | ESPHome's entities: `Learn` button, `Button` sensor, Home Assistant event and two actions | As listed; no text sensor of the last code, which is more to keep right | as listed |
| 7 | Status if the ESPHome way fails for a reason not quickly fixed | Stay listed, record why; Readout wanted needs the whole check | not-supported, work kept |

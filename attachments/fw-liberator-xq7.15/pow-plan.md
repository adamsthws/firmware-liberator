# Sonoff POW (product `POW`, firmware model `PSC-B01-GL`): plan towards Readout wanted

Planned 24 December 2026, on `main` at 94d32fa8b. Issue: fw-liberator-xq7.15.
Nothing was changed in the repository: what follows was read from published
sources and from Sonoff's update file, and tried in the ESP8266 emulator on a
test machine with a prototype kept outside the repository.

## The result in brief

**The POW cannot honestly be made Readout wanted by adding a kind alone, as the
MINI and the TH16 R2 were.** Its Sonoff firmware, 2.6.1, is a generation
earlier than every ESP8266 kind's, and three things the ESP8266 route takes
for granted do not hold for it:

1. **Its stores.** 2.6.1 keeps its Wi-Fi, its eWeLink identity and its model in
   one packed record in clear at 0x78000 and 0x79000 (0x7A000 says which), not
   in the encrypted JSON records at 0x78000 and 0xF9000 that
   `esp8266_stores.py` reads. The emulator's flash builder, the stub's device
   record, the readout's scrub, the kept identity and the way back to
   Sonoff's firmware all read the encrypted records, **and so does the
   installer itself**, for the Wi-Fi it joins: on 2.6.1 it finds none and
   raises its own open network (seen). Today the scrub refuses such a flash
   (`Missed`: no key), so no copy would be sent: safe as far as read, but no
   readout.
2. **Its flash.** 2.6.1 keeps an energy history above the first megabyte
   (seen writing 0x105000, 0x109000 and 0x10B000 in the emulator). On a 1 MB
   flash it does not stay up: a loop over the history's dates never ends and
   the SDK's software watchdog restarts it, every start. So a real POW on
   2.6.1 has a flash chip larger than 1 MB (inferred), where every ESP8266
   kind, the installer's one layout (`esp8266-1m`) and the emulator's test
   copies are 1 MB. Which size map its boot header names is not known; the
   POW R2's public flash names map 4 (4 MB, 512+512 KB).
3. **Its meter.** The first ESP8266 kind with one. Sonoff's firmware keeps a
   calibration record of its own in flash; the three firmwares assume three
   different constants for the same board.

The firmware itself is no obstacle, as the emulator shows: on a 2 MB test
flash with a settings record made from its code, 2.6.1 joins the emulated
Wi-Fi, registers at the stub as `PSC-B01-GL` 2.6.1, stays up, reports
"power": "56" for 5 Hz of pulses driven on GPIO14 from outside, takes the
tool's update command and starts the installer from user2.

So the plan is four parts in order, each landing on its own, and **the POW
stays listed (not supported) until parts A and B are proven**. Parts A and B
are the route's, not the POW's; the POW R2 needs part B whatever happens
here, as its public flash names size map 4.

## What was found, and what each rests on

### Its firmware file

- FlashDumps at `4d3556605da2ce101382a01b6fb7d84e68c3df2a` (the commit
  `public_dump.COMMIT` pins) publishes
  `IoT/zOTAz/eWeLink/eWeLink_Sonoff-Pow_(FWSW-01P)_ESP8266_v2.6.1_user1.bin` and
  `..._user2.bin`, 426,980 bytes each, SHA-256
  `5f921b2500282a5f87b7822102695df71fc9c1d3479b7a4b3701ef2666a72bd3` and
  `7fcb1735b45ebddfa5103484d7b31e6d8e2d63babe84e970a4b103a5749d6a0b`: byte for byte the two files eWeLink offered a POW whose
  first stage was sent in (compared 24 December 2026). **So the tooling pins the
  public copy, as for every other ESP8266 kind; nothing private is needed.**
- No whole flash of a first POW is in FlashDumps at that commit, and no other
  version of `FWSW-01P` (its `IoT/zOTAz/eWeLink/` and `IoT/ESP8266/` were
  listed whole). The POW R2's flash is there
  (`IoT/ESP8266/ESP8266_WS_04H1-aka-_Sonoff_POW_R2.bin`, another build,
  `FWSW-01P76` 3.5.0, with the encrypted stores).
- The file is an `ea` image as the others are, NONOS SDK `2.2.0(f28eaf2)`
  compiled 6 February 2018 (the 3.x apps are on `2.2.0(e563851)` of June 2019),
  build name `FWSW-01P`. **It names no model**: `PSC-B01-GL` is only in the
  device's settings record. It holds `ca-17727.cer` in the 3.x apps' shape,
  which `flash.trusting` replaces as it is.
- It is 44,060 bytes under the updater's slot limit (`flash.SLOT_LIMIT`).

### Its stores, read from its code (user1, disassembled as `docs/espressif-research.md` says)

- **Settings, identity and model in one record**, 0x1C0 bytes, in clear, kept
  at 0x78000 and 0x79000, the first byte of 0x7A000 saying which is live (0 the
  first); a save writes the other copy, then the flag (the loader at
  `0x40230710`, the saver at `0x40230814`). Its fields, by offset in the
  sector: the SDK's `station_config` (name 0, password 32, 103 bytes); model
  103 (21 bytes); device id 124; key 135; station MAC 172 and soft-AP MAC 178;
  the soft AP's address 10.10.7.1; the SDK's `softap_config` at 196
  (`ITEAD-<device id>`, `12345678`); the word `0x17EAD000` at 0x130, which
  says the factory has written it; the dispatch server's name at 0x134 and
  port at 0x168; the server's address once resolved at 0x16C; then 0x50 bytes
  not understood.
- No factory record at 0xF9000 or 0xFA000: the factory's command
  (`AT+SEND=`, JSON with `deviceid`, `factory_apikey`, `sta_mac`, `sap_mac`,
  `device_model`) writes those into the record above (`0x402396f8`).
- **The chip seal at 0xF8000 is the 3.x one** (bytes 7, 170, 0x6A4, 0x6AD;
  written at `0x40230984`, checked at `0x40230a6c`, an endless loop where it
  fails). Seen: with the seal made for another flash chip's id, the emulated
  device restarted after `factory?` at every start and never joined its Wi-Fi.
- **The meter's record**: 20 bytes at 0x7C000 or 0x7D000, 0x7E000 saying
  which: two floats, `A` and `B`, then three words, one of them the relay's
  last state, so the record is written again at every switch (seen: once a
  start). The app's own data and its reset of the record hold `A` 11.34 and
  `B` 0 (`0x4023fcef`); `AT+PARAM_A=` and
  `AT+PARAM_B=` set them, and `AT+FREQ?`, `AT+AVFREQ?` and `AT+POWER?` read the
  meter, over the serial line, in the factory's mode. Whether Itead set them
  for each device is not known: no real POW's flash has been seen.
- **An energy history above 1 MB**: records loaded and saved through
  `0x4023ebac`, whose sector is `(n + 0x100) << 12`. Where the read gives
  nothing, the record's date is 0, and the count of months from it to now
  is past what the loop's one-byte counter reaches (inferred from the code
  and from where the emulated CPU was).
- The update is the 3.x protocol's shape (`binList`, `downloadUrl`, `digest`,
  `user1.bin`, `user2.bin`, ranged `GET`s), without 3.8.2's
  `ota_fail_reason`.

### Its pins and its meter

| Source, pinned | What it gives |
|---|---|
| Itead's schematic, `Sonoff_POW_Schematic.pdf`, as the Wayback Machine holds it (capture of 13 April 2021 of `itead.cc/wiki/images/5/52/`; Itead's own wiki did not answer on 24 December 2026) | A bare ESP8266 (U6) with a `25Q80` flash (U4); GPIO0 the button; GPIO12 the relay (HK3FF) and the red LED, each through a 2N7002; GPIO15 a second LED through a 2N7002, so **lit when high**, with a 10 kΩ pull-down; an HLW8012 (U8), its CF through 10 kΩ and 15 kΩ to GPIO14, CF1 the same way to GPIO13, its SEL pulled up to 5 V and pulled down by a 2N7002 whose gate is GPIO5, so **SEL is the inverse of GPIO5**; a 0.001 Ω shunt (R10) in the live line; five 470 kΩ and 1 kΩ from neutral to the meter's ground (2351:1); **the low-voltage ground tied to the live line** (R30, 0 Ω) |
| Tasmota 16.0.0 (`1c2173927cdf1be61759bcc3b064b9511a18e5d7`), `TEMPLATES.md` | `{"NAME":"Sonoff Pow","GPIO":[32,0,0,0,0,2592,0,0,224,2656,2688,288,0,0],"FLAG":0,"BASE":6}`: Button1 GPIO0, `NRG_SEL` GPIO5, Relay1 GPIO12, `NRG_CF1` GPIO13, `HLW_CF` GPIO14, Led1 GPIO15 (not inverted) |
| The same, `tasmota_template.h`, module `SONOFF_POW` | The same pins; its comment says the LED is on at 0, its code says Led1 not inverted |
| The same, `xnrg_01_hlw8012.ino`, `tasmota.h`, `my_user_config.h` | The driver goes by the pins, not the module; it is in the standard build (`USE_HLW8012`); 12.53 W, 0.429 V and 0.0159 A for each hertz by default (`HLW_PREF_PULSE` 12530, `HLW_UREF_PULSE` 1950, `HLW_IREF_PULSE` 3500); it times pulses, averaged over 200 ms; as its code is read here, the pulses it takes for the voltage are those counted while GPIO5 was low, which is what the schematic's inverter wants |
| Blakadder's templates (`30d9c9b16014817641f83a0cf8f2f266a0dbaef2`), `_templates/sonoff_Pow` | The same template in the older numbering; "The GND connection of the Pow is connected to the live AC wire"; no sensors on its pins; Itead's recall notice of 1 March 2017 for units of December 2016 and January 2017 "not well suited for 16A" |
| ESPHome's device pages (`a0dbbccd6f601c92c17ccdc2af97a0bb829eec94`), `Sonoff-POW-R1` | `sel_pin: 5`, `cf_pin: 14`, `cf1_pin: 13`, relay GPIO12, button GPIO0; its LED on GPIO15 given as inverted, **against the schematic** |
| ESPHome 2026.10.0 (`704551a6c93c29a311802f7ee97d67a9e9bce718`), `hlw8012` | Defaults 0.001 Ω and 2351, the schematic's; 10.34 W, 0.4086 V and 0.01448 A for each hertz; counts pulses over the update interval; SEL low for the voltage first |
| Itead's wiki page for the POW, as the Wayback Machine holds it (17 December 2019) | 90 to 250 V, 16 A, 3500 W at most |

So the three firmwares disagree by about ten per cent on the same pulses:
Sonoff's default 11.34 W for each hertz (seen: 5 Hz read as "56"), Tasmota's
12.53, ESPHome's 10.34.

Pins that must not be driven: GPIO13 and GPIO14, the meter's outputs (the
S20's template makes GPIO13 an LED: a POW taken for an S20-like device would
lose its voltage and current readings); GPIO0 while the button is held.

Sonoff's 2.6.1, seen in the emulator and read from its code: GPIO12 and GPIO15
its only outputs, GPIO15 high once online; a falling-edge interrupt on GPIO0
and on GPIO14; **GPIO5 and GPIO13 touched only by its factory's test
commands** (`AT+GPIO_...`): it measures power alone and
reports it as text in watts (`"power":"56"`), with `oneKwh` and
`hundredDaysKwh` beside it, and no voltage or current.

### The emulator trial (24 December 2026, bekensim image unchanged)

| Tried | Seen |
|---|---|
| The S20's check with 2.6.1 as its app (`AUTOFLASH_ESP8266_EMU_STOCK_APP`) | `flash.py` refused: "the app holds no key its stores decrypt under" |
| 2.6.1 on the S26R2's flash, a settings record made from its code in place of the stores, no network | Starts, asks `factory?`, puts up its own network at the record's 10.10.7.1, then looks for the home Wi-Fi |
| The same at the stub, the flash 1 MB | Joins the WPA2 network, trusts the stub's CA, `POST /dispatch/device` as `PSC-B01-GL` 2.6.1, registers, asks the date, sends `sledOnline` and `{"init":1,"switch":"off","power":"0","fwVersion":"2.6.1",...}`, asks for `timers` and `timeZone`; **then restarts, every time** (7 starts in 300 s). bekensim's `--trace-pc` showed the SDK's software-watchdog handler calling its restart; ending the run inside the busy stretch showed the CPU in the app's days-in-a-month function (`0x40236eb0`) called from the meter's history code (`0x4023ff43`, `0x4023ff86`), whose loop counter is a byte compared with a 16-bit count of months |
| The same, the flash 2 MB (the second megabyte erased, its header still naming map 2), the seal made for a 2 MB chip | **One start, online for the 3.5 minutes watched**, its clock keeping the wall's; writes at 0x105000, 0x109000, 0x10B000; asks for `timers` and `timeZone` again every 5 s, the stub answering with an empty list and 0, which is not what it wants |
| The same, the seal left as for the 1 MB chip | Restarts after `factory?` each time, never online: the seal is checked |
| 5 Hz of low pulses on GPIO14 for 40 s of the device's clock, from a script on the control port (`gpio 14 0`, `gpio 14 1`, paced by `status`) | "power": "56", then "28" and "0" after they stopped: 11.34 W for each hertz, the default `A` |
| 50 Hz the same way, on the 1 MB copy | 1,187 pulses given in 23.7 s of the device's clock: the port keeps that rate. What the firmware read of them was not seen, as it was restarting |
| A prototype kind's check (`emulator_check.py`), its first way | See "The first way" below |

### The first way (readout, Tasmota and back) with the prototype

Run as `emulator_check.py` runs it, on a 2 MB test copy with the made settings
record, the kind a prototype (the S20's with the POW's product, model and
template, no meter):

- **The tool found the device and Sonoff's 2.6.1 took the tool's update**: B1
  read `PSC-B01-GL`, stock 2.6.1, from the stub's account; the update command
  was sent as for every ESP8266 kind; 2.6.1 fetched the installer's
  `user2.bin` in ranges (296,516 bytes, whole after 10.3 s), said
  `reboot to use2`, and boot.bin 1.7 started it (`jump to run user2 @ 81000`).
  **So the update command, the slots, boot.bin and the installer's entry fit
  2.6.1 as they fit 3.x.**
- **The installer then found no Wi-Fi to join.** It started (`own image:
  0x81000 to 0xd1000`, `Sonoff's firmware in user1 starts after a power
  cycle`) and raised its own network (`AP ready: autoflash-recovery-8E01`):
  its reader of Sonoff's Wi-Fi (`firmware/helper/esp8266/main/stock_esp8266.c`)
  knows only the encrypted settings store. The tool waited 196 s, then asked
  for the reader's own network to be joined, which an unattended run does not
  do. The run was stopped there; nothing past it was seen (the read, the
  scrub's refusal, Sonoff's firmware chosen again).
- The ESPHome way stopped at once, as meant: no ESPHome is built for the
  prototype.

So a real POW given a readout today would get the installer, lose its Wi-Fi
for the time of the readout, ask its owner to join an open network, and then
have its copy refused by the scrub: every step safe as far as read, none
useful.

## What bekensim can do for the meter without a new image

- **Pulses from outside: yes.** The control port's `gpio PIN 0|1` goes through
  the ESP8266 model's edge latch (`esp_gpio.cpp`, `update_gpio_interrupts`),
  so a falling edge raises the GPIO interrupt a firmware attached; `outputs`
  gives each output's level, so the relay (GPIO12) and SEL (GPIO5) can be
  read; `status` gives the device's clock, so pulses are paced by the
  device's time, not the wall's. Sonoff's 2.6.1 counted them (above).
- **Its limits.** Commands are taken every 1024 instructions, or every
  millisecond while the CPU idles, and several pulses taken at once latch as
  one. Tens of hertz are sound; the 540 to 560 Hz an HLW8012 gives on CF1 for
  230 V are not. So the power and the current can be a real board's rates
  (about 9.7 Hz and 30 Hz for 100 W at 230 V), the voltage cannot.
- **The smallest honest check**: an outside meter in the device's supervisor
  (below) that pulses CF only while GPIO12 is high, and CF1 at the current's
  rate while GPIO5 is driven high and at a made-up low rate otherwise; the
  check's own end-of-run step then finds the power drawn with the relay on
  and none with it off, on Tasmota and on ESPHome (`fault_verdicts.CONFIRMS`,
  which rests on the power where the voltage does not show the switch). It
  shows each firmware counts CF on GPIO14 and follows the relay; it shows
  nothing of the voltage, nor of a real HLW8012's rates or duty.
- **Not worth an image change for this device.** `--board` on the ESP
  backend (patch 0037 says it is refused "until its pins are written") would
  give true rates, but means a new image everywhere. See the decisions.

## Every place that takes an ESP8266 kind to have no meter

| Where | What it says or does | What it needs |
|---|---|---|
| `tools/espressif/emulator/esp8266/device.py:21`, `:79-80` (`write_board`) | "nor its board a meter"; writes no board | The outside meter started with the buttons' follower, for a kind with a meter |
| `tools/espressif/emulator/esp8266/check.py:192-195` (`meter_demand`) | Docstring: "nothing, as no ESP8266 device has one yet"; the code already asks `fault_verdicts.run_meter_demand` | The docstring; the code holds |
| `tools/espressif/emulator/esp8266/fault_suite.py:1662` | Takes `check.meter_demand` | Nothing: follows |
| `tools/repo/fault_verdicts.py:106`, `:109-121` (`SONOFF_METER_LEFT_OUT`, `meter_demand`) | A kind with a meter is held to `CONFIRMS` on Sonoff's firmware too | The POW left out on Sonoff's firmware if 2.6.1 does not answer `uiActive` (to be seen), with why, as the Dual R3 is |
| `tools/ewelink/relay.py:165-171` (`reading`) | Takes `voltage` and `power` only as whole hundredths | A power sent as text in watts, as 2.6.1 sends it, read too |
| `tools/espressif/emulator/board.py:180-183` (`Wiring.of`) | Gives a wiring to any kind with a meter whose chip has a template order; an ESP8266's has one, so it goes on to look for a CSE7766 or CSE7761 and gives None only because the template has neither | Held by a test for an ESP8266 kind with an HLW8012: None, as its meter is not QEMU's (`tests/espressif/emulator/test_board.py:70` already says `kind.chip in board.SOCS`) |
| `tests/autoflash/test_kinds.py:296-358` | The kinds made from the S20 may change the fields listed for each | The POW's row: `tasmota_gpio`, `stock_model`, `has_meter`, `esphome_saved_entities`, and the new flash field of part B |
| `tests/autoflash/test_kinds.py:999-1009` | A kind has a meter exactly where its ESPHome names a meter platform; `hlw8012` is in the list | Nothing: holds the POW's config to `has_meter` |
| `tests/repo/test_esp8266_identity_room.py:22-48` and `tools/espressif/esp8266_identity.py:66-91` | Each saved entity is counted as two words | **Wrong for a meter**: `energy-totals.yaml` saves four doubles, three words each. Count words (below) |
| `tools/autoflash/report.py:508-511`, `:594`, `:639`, `:685`, `:696`; `report_data.py:398` | Go by `Kind.has_meter`, whatever the family | Nothing |
| `tools/autoflash/routes/esp8266/` | No step carries a calibration; none is needed for a readout | Part D, and only once a real readout shows what `A` and `B` hold |
| `devices/shared-esphome/README.md` | Every meter read every 2 s, each with totals, power reading, overload, derived power | The POW's config includes them as the S61's does |

## The design, smallest first

### Part A: Sonoff's earlier stores (the route's)

One module, `tools/espressif/esp8266_settings_v2.py`, beside
`esp8266_stores.py`: the record's layout (above), `read(flash)`,
`written(record)` and `live(flash)`, found by what the flash holds (the word
at 0x130 of the live copy), never by a kind's name, so any device on a 2.x
app is covered. Then each reader of the stores takes either:

- `flash.py`: `with_stores` writes this record, with the meter's record as the
  factory's reset leaves it, where the app carries no stores' key;
  `stub_device` and `from_readout` read it. No public POW flash exists, so the
  record is **made from the firmware's code, and proven by the firmware
  reading it** (it joins the Wi-Fi named, registers with the id, key and model
  written, raises its network at the address written). The page says so.
- `esp8266_scrub.py`: the record's Wi-Fi starred, its id, key and MACs made
  up, its own network's name made again, the server's name kept where it is
  eWeLink's and its address zeroed, the bytes not understood zeroed; the
  values taken out searched for through the whole copy as now. A flash with
  neither kind of stores is refused as today.
- `routes/esp8266/helper.py` (`stock_wifi`, `identity_for_helper`),
  `esp8266_identity.py` (`from_flash`, `stores_of`) and
  `routes/esp8266/sonoff.py` (the four places that take `key_in`): the
  identity from the record, kept in the same `SonoffID` form (the factory's
  own five fields), and on the way back the record written again in place of
  the encrypted stores. These matter only to the conversion ways of the
  check; a readout never reaches them.
- `readout_esp8266.firmware_of`: an app counted as Sonoff's by this record
  too.
- **The installer** (`firmware/helper/esp8266/main/stock_esp8266.c`,
  `layout_esp8266.c`): where the encrypted store gives no Wi-Fi, the name and
  password at 0 and 32 of the live copy of this record, taken only where its
  word at 0x130 is the factory's. A new build of the ESP8266 installer, so
  its host tests, `update_firmware.py`, its pins in `artifacts/`, and every
  proof that rests on the installer run again as that build's rule has it
  (`helper_check.py`, each ESP8266 kind's check).

### Part B: a flash larger than the megabyte its header names (the route's)

What a real POW's flash is has to be allowed for both ways it can be, as
nothing shows which:

- **B1, the chip larger than the map** (header map 2, a 2 MB or 4 MB chip,
  the firmware using what is above): the tool's layout is right as it is.
  Needed: the test copy's size and bekensim's flash id for it
  (`flash.EMULATED_FLASH_ID` by size), a kind's field for the emulator alone,
  as `psram_mb` is (`flash_mb`, 1 unless said); `esp8266_seal.flash_id`
  taking a chip at least the size of the copy, not exactly it, or the scrub
  zeroes a real POW's seal and its kept copy starts on no chip;
  `flash.sealed_for` and `built` the same; the readout's copy the megabyte
  the map names, the history above it never read (it is the owner's
  consumption, and the copy has no use for it).
- **B2, the header naming map 4** (as the POW R2's public flash does: the
  SDK's parameters at 0x3FD000, the radio's data below them): a second layout
  in `routes/esp8266/images.LAYOUTS` and in the installer's build, which
  today has one (`readout_esp8266.reads` unpacks exactly one, on purpose).
  For a readout: the installer started from user2, the flash read whole, and
  Sonoff's firmware chosen again, on that layout. For a conversion it takes
  option A, as an unprobed boot.bin does. **This is the POW R2's first
  commit**; the POW needs only that a device on it is either read out
  whole or turned down with Sonoff's firmware left running by itself.

The POW's kind is given `layout="esp8266-1m"` and `flash_mb=2`, the smaller
claim; its check is run on B1's test copy and, before its status moves, once
on a copy with a map 4 header, which must end either way above.

### Part C: the kind, its ESPHome, its check, its pages

- `SONOFF_POW`, made from the S20's: `product=POW` matched whole (so `POWR2`,
  `POWR3`, `POWR316` and the rest are never it), `stock_model="PSC-B01-GL"`,
  Tasmota's template above on the Sonoff Basic module (the driver goes by the
  pins; module 6 adds nothing the route needs), `has_meter=True`,
  `esphome_saved_entities` as counted, `flash_mb=2`. `RELEASES["PSC-B01-GL"]`
  the two FlashDumps files.
- `devices/sonoff-pow/esphome.yaml`: board `esp01_1m`, DOUT, relay GPIO12,
  button GPIO0, status LED GPIO15 **not inverted** (the schematic's, against
  ESPHome's page), `hlw8012` with `sel_pin: 5`, `cf_pin: 14`, `cf1_pin: 13`,
  0.001 Ω and 2351, read every 2 s, with `meter-report`, `energy-totals`,
  `power-reading`, `overload` and `derived-power` as the S61's.
- The identity's room: its ESPHome saves 72 words (the Wi-Fi's 52, the relay's
  4, the totals' 14, the overload's 2: a word for each four bytes and one for
  the checksum, to be held to ESPHome 2026.10.0's `preferences.cpp` when
  built), leaving 224 bytes; a POW's identity record, its five fields, is 216
  (`sonoff_identity.to_record`). It fits by 8 bytes, with no room for a
  calibration given later. `esp8266_identity.esphome_own` and the room's
  test are made to count words, as a double takes three, not two: today's
  count would call the room 240.
- The outside meter (`tools/espressif/emulator/esp8266/meter.py`, started by
  `device.py` for a kind with a meter): the board's numbers in one place,
  100 W at 230 V as the Beken board's, its rates the datasheet's for the
  schematic's parts; a test holds them to ESPHome's constants.
- Pages: `README.md` (before anything else: its case and pins are live, never
  a serial adapter with the mains on; 16 A and 3500 W by Itead's page; the
  2017 recall; what its meter reads on each firmware), `esphome.md`,
  `research.md` (all of the above, with the method), the README rows,
  `llms.txt`, `listed.json`, `status.json`, the emulator's README rows,
  `docs/espressif-research.md` ("The POW's build", the earlier stores, the
  flash above 1 MB), `docs/emulator.md`, `docs/adding-a-device.md` (an
  ESP8266 device on a 2.x app; a kind with a meter), `CHANGELOG.md`.

### Part D: the calibration (later, and only on evidence)

Nothing is carried across until a real POW's readout shows whether `A` and
`B` differ from 11.34 and 0. The readout answers it: as the scrub's code is
read, it leaves 0x7C000 to 0x7E000 of any device but an RF bridge as they
are (they name nothing), so the copy holds them, which a test is to hold; a
line in the readout's findings says them (`firmware_findings.py`, a detector).
If they are set for each device: Tasmota's `PowerCal` would be `A` × 1000
(its driver reads 1000 W for a pulse every `PowerCal` microseconds, so
`PowerCal` / 1000 watts for each hertz, which is what `A` is, as the 5 Hz
read as 56 W shows); ESPHome's power multiplied by `A` / 10.34; `B`, an
offset in watts, has no place in Tasmota. Voltage and
current have no Sonoff calibration to carry: 2.6.1 does not measure them.

## Changes in build order, each a commit of its own

1. **Research recorded, the POW still listed.** `devices/sonoff-pow/README.md`
   (its chip: an ESP8266, by Itead's schematic; what holds it up),
   `devices/sonoff-pow/research.md` (new), `docs/device-research.md`,
   `docs/espressif-research.md`, `devices/listed.json` (`chip`), the report
   schema if the list changes it. No code. *Lands whatever else is decided.*
2. **The room an ESP8266's ESPHome leaves the identity, counted in words.**
   `esp8266_identity.py`, `tests/repo/test_esp8266_identity_room.py`,
   `kinds.py` (the field's comment). Every kind's count unchanged in bytes;
   test: a config with a restored double is counted three words, and one
   whose record no longer fits fails.
3. **Sonoff's earlier settings record** (part A's module and its tests: a
   record made, read, written again byte for byte; a sector that is not one
   refused; the live copy by the flag).
4. **The emulator's flash builder and stub take it** (`flash.py`,
   `esp8266/README.md`, `tests/espressif/emulator/esp8266/test_flash.py`).
5. **The readout's scrub takes it** (`esp8266_scrub.py`,
   `readout_esp8266.py`, their tests: every value of a made-up record gone
   from the copy in every form; the copy read again; a record left as it was
   raises `Missed`).
6. **The installer joins the Wi-Fi an earlier Sonoff app saved** (the C
   reader, its host tests, the build and its pins; `helper_check.py` on a
   2.6.1 test copy: it joins the home network from user2, and with the
   record's word spoilt raises its own network as now).
7. **The identity and the way back take it** (`helper.py`,
   `esp8266_identity.py`, `sonoff.py`, their tests).
8. **A flash chip larger than the map** (B1: `kinds.py` `flash_mb`,
   `flash.py`, `esp8266_seal.py`, `fault_verdicts.py` where it judges a
   copy's size, tests).
9. **The size map 4 layout, for a readout** (B2), with its own emulator
   proof on a test copy made from the S26R2's megabyte and a map 4 header.
   *The first commit of the POW R2's work if the maintainer prefers; the POW
   then waits for it.*
10. **A meter driven from outside the ESP8266 emulator** (`meter.py`,
   `device.py`, `check.py`'s docstring, `relay.reading`, `fault_verdicts`,
   `docs/emulator.md`, tests). No device has it yet; the S20's check run
   again to show nothing moved.
11. **Sonoff POW: Readout wanted** (part C), with its ESPHome built and
    pinned, and its checks' results.

## Checks and tests

- Unit tests with each commit, as above; `tests/run.py`, the linters and the
  oldest Python before any lands; each commit tested in a detached worktree.
- `emulator_check.py sonoff-pow` on a test machine through `remote_tree.py`:
  read out first, the copy kept whole and started on the chip it is sealed
  for, back online by itself; to Tasmota and back; to ESPHome and back; the
  identity kept each way; the button switching the relay on each firmware;
  the meter confirming the switch on Tasmota and ESPHome.
- The same once on a test copy whose header names map 4 (part B2).
- The S20's and the Dual R2's checks again after commits 4 to 8, as they
  share what changed; every ESP8266 kind's after the installer's new build.
- **Mutations, each run once and recorded, each must fail:**
  - the test copy 1 MB: the device never stays online (seen);
  - the seal made for the 1 MB chip on the 2 MB copy: never online (seen);
  - the outside meter's CF on GPIO13: Tasmota and ESPHome read no power with
    the relay on, and the meter's demand fails;
  - the scrub's new branch returning the record as read: `Missed`, nothing
    kept to send;
  - the settings record's flag byte pointing at an erased copy: the device
    asks to be paired, and the check's wait for it online fails;
  - the installer's new reader given a record without the factory's word:
    it raises its own network, and the readout's wait for it on the home
    Wi-Fi fails (seen today, the reader absent).
- No second, earlier app: none of `FWSW-01P` is published (searched: FlashDumps
  at the pin, both folders). The page says only 2.6.1 was run.

## What stays unproven

- **A real POW's flash**: its chip, its size, the size map its header names,
  its boot.bin (the test copy's is the S26R2's 1.7; an unlisted one takes
  option A in a conversion and does not matter to a readout). Itead's
  schematic names a 1 MB part, on which 2.6.1 as emulated cannot stay up.
  bekensim's ROM gives the SDK the flash file's size, so in the emulator a
  header naming 1 MB did not stop 2.6.1 reading above it; whether a real
  chip's ROM does the same is not known, and if it does not, a real POW's
  header names a larger map (B2).
- **The settings record's truth on a real device**: it is made from the
  firmware's code. 0x50 of its bytes are not understood and are written as 0.
- **What eWeLink answers** 2.6.1's `timers` and `timeZone` question: with the
  stub's bare answer, and with one naming both (an empty list, 0), it asks
  again every 5 s. Harmless in the runs made; the stub is left as it is
  unless the check shows otherwise.
- **The meter**: the voltage; a real HLW8012's rates and duty; any reading's
  accuracy; whether `A` and `B` are set for each device.
- **Earlier versions** of `FWSW-01P`, and whether every POW was updated to
  2.6.1.
- Relays, LEDs and the live case: the emulator has none.

## Decisions that are the maintainer's

1. **Whether the POW waits for parts A and B.** Recommended, and the default:
   yes. Land commit 1 now; the POW stays listed. Making it Readout wanted on
   the kind alone would have the tool send a real POW the installer, which
   then leaves its Wi-Fi for an open network of its own, and refuse to keep
   or send what it read, on a flash layout nobody has seen.
2. **A new build of the ESP8266 installer for the earlier Wi-Fi record**, or
   none, a POW's owner then joining the reader's own network by hand at each
   readout. Recommended: the new build. It is about a screen of C beside the
   reader there is, it serves every device on a 2.x app, and the other way
   leaves an attended step the emulator's check cannot take unattended.
3. **Whether B2 (size map 4) is built under the POW's issue or the POW R2's.**
   Recommended: the POW R2's (xq7.39), done before the POW's last commit, as
   its public flash is the only real example of that layout.
4. **A settings record made from code, with no real example.** Recommended:
   accept, said plainly on the page, as the Orb Socket's pins were; the first
   real readout then replaces the inference.
5. **The meter in the emulator: pulses from outside, or `--board` for the ESP
   backend (a new image everywhere).** Recommended: from outside now. Propose
   the image change with the POW R2's work, whose CSE7766 speaks on the serial
   line, which the control port cannot feed at all: one new image for both.
6. **The status LED's sense.** Recommended: the schematic's (lit when high),
   against ESPHome's page.
7. **What the POW's ESPHome leaves out if the identity must share its room
   with a calibration later.** Not needed now. Recommended when it is: a
   shorter kept record (the soft AP's MAC is the station's with one bit set
   on every flash seen), not fewer energy totals.
8. **Tasmota's module.** Recommended: the Sonoff Basic module with the
   template's pins, as every kind but the three that need a driver; not
   module 6.

## What the POW R2 and POW R3 can reuse

- Part B whole: a flash above the map, and the map 4 layout.
- The count of the identity's room in words, and the shared ESPHome files for
  a meter on an ESP8266.
- `relay.reading` taking a power sent as text.
- The page's warnings (live case and pins, the R1 and R2 terminals differing).
- Not the outside meter: theirs is a CSE7766 on the serial line. Not part A:
  the POW R2's public flash holds the encrypted stores.

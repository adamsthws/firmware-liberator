# Sonoff POW R2 (product `POWR2`, firmware model `PSC-B67-GL`): plan towards Readout wanted

Planned 24 December 2026, on `main` at 4cefa0a3d. Issue: fw-liberator-xq7.39.
Nothing was changed in the repository: what follows was read from published
sources, from the public flash and update files, from the repository's code,
and tried in the ESP8266 emulator on a test machine with a prototype kept
outside the repository (a tree sent with `remote_tree.py`, removed after).

## The result in brief

**The POW R2 cannot honestly be made Readout wanted by adding a kind alone.**
Its Sonoff firmware is no obstacle: 3.7.1 starts in the emulator on a 4 MB
copy of the public flash, joins the Wi-Fi, registers as `PSC-B67-GL` 3.7.1,
stays up without a meter, switches GPIO12 from GPIO0, and takes this tool's
installer by its own updater. Its stores are the encrypted ones the tool
reads. What stops it is what comes after:

1. **Today's installer cannot read it out, and would leave a real one on the
   installer** (seen). It is built for one megabyte: on the 4 MB copy it said
   `flash size: 1048576`, looked for the boot parameter at 0xFD000 where this
   flash keeps it at 0x3FD000, and said `fallback: none - nothing but this
   helper would start`. Sonoff's updater had just written the parameter
   naming user2 at 0x3FD000, so every later start is the installer's. **A new
   build of the ESP8266 installer is needed, and with it every proof that
   rests on the installer.**
2. **Today's scrub would send the owner's energy history** (seen). 3.7.1
   keeps records above the first megabyte (0x103000 to 0x120FFF, written as it
   starts and through the day); the scrub passes a 4 MB copy with all of that
   as read. It also passes a copy cut short of what its header names, and
   returns it 64 bytes longer than it was given: a bug today, though nothing
   reaches it (the readout refuses a read that is not 1 MB first).
3. **The emulator cannot be its meter without a new image.** The control
   port has no command that feeds a UART. bekensim's one way in,
   `--uart1-rx`, feeds one burst once: given five CSE7766 frames, Sonoff's
   3.7.1 faulted in its receive handler the first time and read nothing the
   second.
4. **Its ESPHome, with the meter's saved values, leaves the identity 4 bytes
   too little room** (measured: the record is 228 bytes, the room 224).

So the plan is seven commits in order, the first two landing whatever else
is decided, and **the POW R2 is listed (not supported) until commit 7**. A
new emulator image is not in them: the meter stays unproven in the emulator,
said plainly, unless the maintainer chooses otherwise (decision 2).

Each of the POW plan's forecasts, checked:

| Forecast | Found |
|---|---|
| Its public flash has the encrypted stores | **Yes.** Settings at 0x78000 and 0x79000, factory record at 0xF9000 and 0xFA000, read by `esp8266_stores.py` under the key already in `KNOWN_KEYS` |
| Its header names size map 4 | **Yes**, and boot.bin 1.7 prints `SPI Flash Size & Map: 32Mbit(512KB+512KB)`. But the public file is 2 MB: the SDK's parameters, at 0x3FD000 on that map, are not in it |
| Its meter is a CSE7766 on the serial line | Tasmota's module and ESPHome's page say so; Sonoff's app holds `AT+C76...` factory commands. No Itead schematic was found |
| The control port cannot feed it | **Yes**, and bekensim's own `--uart1-rx` is no meter either (above) |
| A restored double takes three words | Taken over from ESPHome's source as the POW plan read it, **not checked again**: to be held to `preferences.cpp` when built. By that count the identity does not fit |
| A flash larger than the map wants `flash_mb` and the seal's rule relaxed | **Neither is needed here.** The flash is the size its map names: the kind takes a second layout (`esp8266-4m`), and `esp8266_seal.flash_id` already takes a 4 MB chip's id for a 4 MB copy (seen: the scrub made the seal again for `0x1640EF`). `flash_mb` stays the POW's question |

## What was found, and what each rests on

### Its firmware files

- FlashDumps at `4d3556605da2ce101382a01b6fb7d84e68c3df2a` (the commit
  `public_dump.COMMIT` pins) publishes
  `IoT/zOTAz/eWeLink/SONOFF_POW-R2_(FWSW-01P76)_ESP8266_v3.7.1_user1.bin` and
  `..._user2.bin`, 458,148 bytes each, SHA-256
  `2f0f1ca3508d78a4122f5723ce698da340eb6170c608f0682a93e7513b88f5ba` and
  `09a5e02e45ead79d09c1d56dce03392a09e6f3a2123dc9314fd57c266a8a38bd`: **byte
  for byte the two files eWeLink offered a POWR2** whose first stage was sent
  in (compared 24 December 2026). So the tooling pins the public copy;
  nothing private is needed.
- It is an `ea` image on NONOS SDK `2.2.0(e563851)`, build name `FWSW-01P76`,
  built 1 September 2025 by its own stamp, naming two models, `PSA-B67-GL`
  and `PSC-B67-GL`. It holds one `ca-17727.cer`, which `flash.trusting`
  replaces as it is. It is 12,892 bytes under the updater's slot limit
  (`flash.SLOT_LIMIT`).
- **An earlier public app**: the public flash's own user1,
  `IoT/ESP8266/ESP8266_WS_04H1-aka-_Sonoff_POW_R2.bin` (2,097,152 bytes,
  SHA-256 `61976fad6a85e9585de1ee2942ad3f886ef0641f1502bb833e024d6529f4ae14`),
  is 3.5.0 of the same build (built July 2020), with the same stores and the
  same factory commands. No update file of another version of `FWSW-01P76` is
  in FlashDumps at that commit (its tree was listed whole). First stages show
  3.7.0 too: no file of it is published.
- Siblings, for xq7.43 and after: `SONOFF_POWR3_(FWSW_01P76OYO)_ESP8266_v1.2.1`
  (names `PSF-P76-R3`) and `eWeLink_PSF-X67_(FWSW_01P761MB85)_ESP8266_v3.6.4`
  (names `PSF-B67-GL`), both on the same SDK, both with the `AT+C76...`
  commands.

### The public flash, sector by sector

| Where | What it holds |
|---|---|
| 0x0 | boot.bin 1.7 (`5d6f877`), header `e9 03 00 40`: QIO, **size map 4** |
| 0x1000 to 0x6FFFF | user1, Sonoff's 3.5.0 |
| 0x78000, 0x79000 | the settings store, twice; 0x7A000 one byte (0) |
| 0x7C000, 0x7D000 | a 92-byte record, twice; 0x7E000 one byte saying which (below) |
| 0x7F000 | the firmware's copy of its CA |
| 0x81000 to 0xF7FFF | erased: user2 never written (this device never took an update) |
| 0xF8000 | the chip seal's sector, filled |
| 0xF9000, 0xFA000 | the factory record, twice: `device_model` `PSC-B67-GL`, `uiid` "-1" |
| 0xFB000 to 0x102FFF | erased |
| 0x103000 to 0x10BFFF | nine sectors of small records, in threes: two copies and a byte saying which |
| 0x10C000 to 0x1FFFFF | erased; **the file ends here** |

Its settings hold no dispatch address and no account's key, and its Wi-Fi is
the name and password the app itself carries for the factory: this device
was never paired, so its records above 1 MB are nearly empty.

**What the file does not show**: anything from 0x200000 up, so the SDK's
parameters (0x3FD000 to 0x3FFFFF on map 4), the radio's init data (0x3FC000)
and calibration (0x3FB000: 3.7.1 prints `rf cal sector: 1019`). That a real
POW R2's chip is 4 MB rests on the header, on boot.bin's line, and on two
owners' reports in Tasmota's issues (#5360, "flash size 4M"; #3838, "The
units have 4MB flash chips", an ESP8266EX by esptool's output). Tasmota's
module comment says ESP8285, against both.

**The seal could not be read back**: the sector's word, taken with the
factory record's MAC, gives no flash chip's id of any size. Either the
chip's own MAC is not the factory record's, or the file is not one device's.
The emulator settles what the firmware does with it (below); what a real
one's seal holds, a readout will show.

### Its pins and its meter

| Source, pinned | What it gives |
|---|---|
| Tasmota 16.0.0 (`1c2173927cdf1be61759bcc3b064b9511a18e5d7`), `TEMPLATES.md` | `{"NAME":"Sonoff Pow R2","GPIO":[32,3072,0,3104,0,0,0,0,224,320,0,0,0,0],"FLAG":0,"BASE":43}`: Button1 GPIO0, CSE7766 TX GPIO1, CSE7766 RX GPIO3, Relay1 GPIO12, Led1 inverted GPIO13. The S31's line is the same list on BASE 41 |
| The same, `tasmota_template.h`, `SONOFF_POW_R2` | "Sonoff Pow R2 (ESP8285 - CSE7766)"; GPIO12 "Red Led and Relay (0 = Off, 1 = On)"; GPIO13 "Blue Led (0 = On, 1 = Off)"; "Serial RXD 4800 baud 8E1 CSE7766 energy sensor" |
| The same, `xnrg_02_cse7766.ino`, `support.ino` | "Needs GPIO_CSE7766_RX only"; `begin(4800, SERIAL_8E1)`; on the hardware UART it calls `ClaimSerial()`, which sets the serial log to none and stops Tasmota reading the line as commands. The chip's coefficients in a frame are taken as the calibration only while a setting still holds Tasmota's default. The driver goes by the pin, not the module: no code names `SONOFF_POW_R2` in the files read (`tasmota.ino`, `support*.ino`, `settings.ino`, `xdrv_03_energy.ino`) |
| The same, `my_user_config.h`, `tasmota_configurations.h` | `USE_CSE7766` is in the standard build (the one this tool pins for the ESP8266); lite has no energy drivers |
| Blakadder's templates (`30d9c9b16014817641f83a0cf8f2f266a0dbaef2`), `_templates/sonoff_Pow_R2` | The same template in the older numbering; "The GND connection of the Pow is connected to the live AC wire"; "DO NOT CONNECT ANY SENSORS TO THESE DEVICES"; terminals "Lo-E-E-Li-N-N" on the R2. It names no chip, flash or rating |
| ESPHome's device pages (`56eeef6f205b3aa0d7943c3710ba1f0ef0965f3a`), `Sonoff-POW-R2` | Button GPIO0, relay GPIO12 "and its status LED", blue LED GPIO13 (HIGH = off); `uart: rx_pin: RX, baud_rate: 4800, parity: EVEN`; `logger: baud_rate: 0`; `board: esp01_1m` |
| ESPHome 2026.10.0 (`704551a6c93c29a311802f7ee97d67a9e9bce718`), `cse7766` | 4800 8E1 with RX enforced as the config is checked; each reading is the frame's own coefficient over its cycle: no stored calibration; a frame headed 0xAA ("not calibrated") is dropped |
| Chipsea's CSE7766 datasheet, as the Wayback Machine holds Itead's copy (capture of 28 November 2023) | 4800 bps, 8 data bits, even parity, 1 stop bit; 24 bytes a frame, 54.9 ms; "Receive port RI is reserved"; a 1 mΩ shunt in its reference design |
| Sonoff's product page for the POWR2, as the Wayback Machine holds it (26 February 2021) | "Voltage range: 100-240V AC", "Max current: 15A", "Max Power: 3500W", "3500W(Resistive load)"; "the data is saved on the device every 30 minutes" |
| Itead's product page, the same way (4 October 2018) | "Max. Current: 16A", "Power: 3500W" |
| SonoffLAN (`5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c`), `DEVICES.md`, `core/devices.py` | `POWR2`, uiid 32, with `current`, `power`, `voltage` and `hundredDaysKwh`; `POWR3` and `PSF-X67` under uiid 32 too |
| No Itead schematic or wiki page for the R2 | None found: the Wayback Machine has no capture at the names tried, and its prefix search did not answer. The FCC filing (2APN5-POWR2, granted 26 June 2018) lists a schematic; its exhibits were not read |

So the pins have two sources that agree and were checked on devices by their
authors (Tasmota's module, ESPHome's page); the relay's part, the shunt on
the board and the flash chip's part have none. **The relay's rating is
Sonoff's later page's, 15 A and 3500 W resistive**, the lower of the two
published.

Seen in the emulator on Sonoff's 3.7.1 (the pins it drives, not a board's
wiring): outputs enabled on GPIO5, GPIO12 and GPIO13 and no other; GPIO12
high after GPIO0 was pulled low and let go, reported as `"switch":"on"`.
What GPIO5 is on the board, no source says: Tasmota's template leaves it
unused, and so does this plan.

### The serial line, firmware by firmware

The meter sends on GPIO3 all the time, 4800 baud 8E1, and listens to nothing
(the datasheet). GPIO1 is the ESP's own output: the mask ROM and every SDK
print on it at each start, on Sonoff's firmware too.

| Firmware | What it does with the line |
|---|---|
| Sonoff's 3.7.1 | Reads it as the meter (its receive handler in its IRAM, `0x40101d5c` to `0x40101dbc`); answers factory commands on it in the factory's mode |
| This tool's installer | Its console is write-only (`sdk_trims.c`): it prints on GPIO1 and reads nothing. The meter's bytes are never taken for anything |
| Tasmota 16.0.0 | With the template in its settings before its first start (W1 writes them), the driver claims the UART as it starts: no serial log, no serial commands. Tasmota's own page for the device says not to turn the serial log on |
| This project's ESPHome | `logger: baud_rate: 0`, as every ESP8266 kind's already; `uart` on GPIO3 at 4800 EVEN |

Not seen anywhere: a firmware's start with real frames arriving, since the
emulator sends none.

### Its calibration

**Sonoff's firmware keeps a calibration for each device** (read from its
code; what the numbers mean is inferred):

- A 92-byte record at 0x7C000 or 0x7D000, the first byte of 0x7E000 saying
  which (the loader at `0x4023cc34`, the saver at `0x4023cc80`), read into
  the meter's state as it starts (`0x402345e8`).
- The factory sets it over the serial line: `AT+C76START`, `AT+C76CAPTURE`,
  `AT+C76END=`; `AT+C76CALIBRATION?` reads it back, printing ten of its words
  (`0x40234751` on).
- The public flash's are 100, 0, -21, 102, 0, 103, -48, -21, 102, 0. Four are
  within 3 of 100, which reads as factors in per cent, the others as
  offsets (inferred: the arithmetic was not traced).
- The same record holds the relay's state and the inching width (500), so
  the firmware writes it again at every switch, and as it starts (seen: both
  copies and the flag rewritten at each start).

**Carried across: nothing, for now.** Tasmota and ESPHome both read with the
CSE7766's own coefficients, which each frame carries. Going by the one
public example, that is within a few per cent of what Sonoff's firmware
shows. The readout answers the rest: the scrub leaves these three sectors as
read (they name no one), a line in the readout's findings says the ten
numbers, and once a few real ones are in, and the arithmetic is traced,
Tasmota's three `...Cal` settings can take the factors. ESPHome's would need
room its preferences do not have (below).

### In the emulator (24 December 2026, the bekensim image unchanged)

The test copy: the public flash made 4 MB, the S26R2 donor's init data,
parameters and flag sector moved to where map 4 keeps them, Sonoff's 3.7.1
in user1 trusting the stub's CA, identity made up, the seal made for the
emulated chip and bekensim's 4 MB flash id (`0x1640EF`).

| Tried | Seen |
|---|---|
| The copy on no network | boot.bin 1.7: `SPI Flash Size & Map: 32Mbit(512KB+512KB)`, `jump to run user1 @ 1000`; `rf cal sector: 1019`; station and soft AP up (10.10.7.1), then scanning |
| The copy at the stub, 300 s | Joined the WPA2 network, `POST /dispatch/device` as `PSC-B67-GL` 3.7.1, registered, asked the date and `TZ`, `timers`, `timeZone`, sent `"power": "0.00", "voltage": "0.00", "current": "0.00"` (text, two decimals), asked the time again every minute. **One start, no restart, no wait for the meter.** Wrote 0x7C000 to 0x7E000, 0x78000 to 0x7A000, 0x7F000, and above 1 MB 0x103000 to 0x10B000 and 0x11E000 to 0x120000 |
| The seal made for another flash chip's id | Three starts in 700 million instructions, none past `phy ver`: **3.7.1 checks the seal as it starts**, as the S20's does |
| Everything from 0x100000 to 0x3FAFFF erased | One start, online, up for the 180 s watched; wrote its records above 1 MB afresh; GPIO0 low then high gave GPIO12 high and `"switch": "on"` |
| Five CSE7766 frames (230 V, 100 W) through `--uart1-rx`, 60 million instructions in | `unsupported memory write at 0x00000000 (PC 0x40101d9e)`: the firmware's receive handler stores the byte through a pointer that is null, and the emulator restarts the device. The handler takes that pointer from the ROM's own UART record, which bekensim's emulated ROM is taken not to set up (inferred from the code, not traced). Fed again in the second start, while an update was coming in: no fault, and no reading but 0.00 |
| This tool's installer 5.0.0 offered as an update (`esp8266-emu.sh upgrade`) | Fetched user2.bin whole in 4,096-byte ranges, `reboot to use2`, `jump to run user2 @ 81000`; Sonoff's updater wrote the parameters at **0x3FD000** and the flag at **0x3FF000**. The installer read Sonoff's Wi-Fi from the settings store and joined the home network. `/info`: `flash id: 0x1640ef`, `flash size: 1048576`, `flash chip size: 1048576`, `fallback slot: none`, `boot: normal 0x0`; `/status`: `fallback: none - nothing but this helper would start`. It wrote nothing at 0xFD000 |
| Today's scrub on the copy as the emulated device left it (run on the copy alone, no device) | 4 MB whole: passes, the seal made again for the made-up MAC with `0x1640EF`, **everything above 1 MB as read**. Its first 2 MB, or first megabyte: passes, the seal zeroed, **the result 64 bytes longer than the copy** (it writes the SDK's fields past the end) |

**A prototype kind was not taken through `emulator_check.py`**: its first
way needs the installer to read the flash and choose Sonoff's firmware
again, and the trial above shows today's build does neither on this map.
Nothing past the installer's start was run.

## Privacy: what is above the first megabyte

- **The energy history is there, and would be in the copy** (seen: the
  sectors written; inferred: what they hold, from Sonoff's page, "saved on
  the device every 30 minutes", and the app's `hundredDaysKwh` and `oneKwh`).
  It names no one, but it is a household's consumption day by day: the copy
  has no use for it.
- **The rule**: in a copy larger than the megabyte, the scrub keeps above
  0x100000 only what it can name: the radio's calibration and init data and
  the SDK's parameters, the map's last five sectors, each scrubbed as on a
  1 MB flash. All else there is erased, and the last check finds it erased
  or raises `Missed`. Seen: Sonoff's 3.7.1 starts and stays up on such a
  copy, so the copy kept still starts in the emulator.
- **It fails closed** on a copy whose length is not what its header's map
  names: refused before anything is read (commit 1). Today that is a pass.
- Nothing else of the owner's was found above 1 MB. Below it the stores, the
  SDK's Wi-Fi and the seal are the S20's, which the scrub already takes; the
  92-byte record at 0x7C000 holds calibration, the relay's state and
  settings of the app (inching, power-on state), no name or key.

## The smallest design

### A second layout, not a larger flash

`images.LAYOUTS` gains `"esp8266-4m": esp8266_boot.layout_of(4)`: 4 MB,
user2 at 0x81000 as on map 2, the parameters at 0x3FD000. The slots, the
stores, the seal, the installer's three links and its tail are where they
are on the S20: only the flash's end moves. The kind names it in `layout`,
the field every kind already has; no new field.

### The installer learns the flash's end from the flash (a new build)

One build for both maps, since the links do not move:

- **As it starts under boot.bin**, it reads sector 0's size map. Maps 2, 3
  and 4 (512+512 KB: user2 where the link is) give the flash's size and the
  parameters' three sectors; map 2 gives exactly today's numbers. Any other
  map: it reads nothing and writes nothing, as today on a chip that is not
  1 MB.
- **Under eboot** (a device already converted, whose sector 0 names the
  megabyte Tasmota or ESPHome is built for) the header no longer says where
  Sonoff's parameters go. The size is then the flash chip's own, from its
  JEDEC id, and the parameters are its last three sectors.
- `/info` says both: `flash size` (what it reads and bounds writes by) and
  `flash chip size` (the chip's own, which the line already promises).
  Everything in `layout_esp8266.c` and `platform_esp8266.c` that names
  `FLASH_SIZE_8266`, `PARAMS_A`, `PARAMS_B` or `PARAMS_FLAG` (about fifteen places)
  takes them from that.
- **The tool holds the device to its kind's layout before it reads**: where
  `/info`'s `flash size` is not the kind's layout's, the run stops with
  Sonoff's firmware chosen again, saying what it found, and the report
  carries it (a field, its migration, the nightly alert and a docs line, as
  every refusal has).

What must be proven again with the new build, as the build's rule has it:
its host tests; `update_firmware.py esp8266 bridge` and its pins in
`artifacts/`; `helper_check.py`; **every ESP8266 kind's `emulator_check.py`**
(they all send it); the ESP8266 fault suite's gate. On map 2 the build must
behave byte for byte as 5.0.0 does: a test holds the numbers it derives to
today's constants.

### Converted, it is a 1 MB device with three megabytes unused

Tasmota and ESPHome are built for 1 MB and are written with a sector 0 that
says so: their settings (0xF4000 to 0xFB000), their updates (up to 0xFB000)
and their SDK's parameters (0xFD000) are where they are on an S20, and
nothing of theirs is above the megabyte. So the identity is kept where it is
kept on every ESP8266 kind, and the routes change only where they take the
flash's size for the megabyte the firmware is built for:

- `routes/esp8266/esphome.py`: `UPDATE_END` is keyed by the flash's size
  (`{0x100000: 0xFB000}`); it becomes the megabyte ESPHome is built for.
- `routes/esp8266/sonoff.py`: the boot.bin written on the way back from the
  identity names `PROBE_SIZE_MAP`; it names the kind's layout's map.
  `pinned_installer_upload_size` names `"esp8266-1m"`; it takes any layout
  (the links are the same).
- `routes/esp8266/helper.py`: L1 already turns a map that is not 2 over to
  option A (`not_probed`, reason `layout`), which writes no boot parameter;
  no probe on map 4 is proposed.
- `readout_esp8266.reads` unpacks the one layout there is; it takes the
  kind's.
- Going back from a backup writes all of it, the map's last sectors too, as
  the plans already go by `layout.size` and `layout.params`. One thing to
  hold with a test: Tasmota's `Reset 2` erases "from program end to end of
  physical flash" (`settings.ino`, `ESP.getFlashChipRealSize()`), so on a
  converted POW R2 it takes Sonoff's parameters at 0x3FD000 with it; the way
  back never counts on them.

### The meter: said, not emulated (unless decision 2 goes the other way)

`has_meter=True`: the report and the pages go by it. The emulator's check
asks nothing of an ESP8266's meter, with why
(`fault_verdicts`: a set of the kinds whose meter its emulator cannot be, as
`SONOFF_METER_LEFT_OUT` is for the Dual R3 on Sonoff's firmware), and
`board.Wiring.of` gives no wiring for an ESP8266 kind (today it would hand
back a CSE7766 for QEMU, which never runs one). The pages say that no
firmware was seen reading this meter.

### Its ESPHome and the identity's room

`devices/sonoff-powr2/esphome.yaml`: board `esp01_1m`, relay GPIO12, button
GPIO0, status LED GPIO13 inverted, `uart` on GPIO3 at 4800 EVEN, `cse7766`
read every 2 s with `meter-report`, `power-reading`, `overload`,
`derived-power` and `energy-totals` as the S61's. Counted in words (the
Wi-Fi's 52, the relay's 4, four totals of 3 and their date's 2, the
overload's 2) it saves 72 words, 288 bytes, leaving 224; the identity's
record for a device whose factory record has a `uiid`, as the public
flash's has, is 228 (`sonoff_identity.to_record`, measured). **It does not
fit by 4 bytes.** The smallest way out is one saved value fewer: the yearly
total left out of this kind's ESPHome (`energy-totals.yaml` taking a
variable for it), which gives 12 bytes. Decision 4.

## Changes in build order, each a commit of its own

1. **The ESP8266 scrub refuses a copy that is not the size its header names.**
   `tools/espressif/esp8266_scrub.py` (`Missed` before anything is read),
   `tests/espressif/test_esp8266_scrub.py`: a 4 MB map's copy cut to 2 MB and
   to 1 MB is refused, and no result is ever longer than what went in.
   `CHANGELOG.md`. *A bug found on the way; lands by itself.*
2. **Sonoff POW R2 listed, and what was found.** `devices/sonoff-powr2/README.md`
   and `research.md` (new), `devices/listed.json` (`POWR2`, `PSC-B67-GL`,
   ESP8266), `devices/status.json` (`not-supported`) and its badge, the
   README rows, `website/public/llms.txt`, `docs/device-research.md`,
   `docs/espressif-research.md` ("The POW R2's build": the files, the map,
   the records above 1 MB, the calibration record, the seal checked at
   start), `devices/sonoff-pow/research.md` (its forecasts, corrected),
   `report_schema.py` run again. No code. *Lands whatever else is decided.*
3. **A second ESP8266 layout, size map 4, in the tool and the emulator.**
   `routes/esp8266/images.py` (`LAYOUTS`), `readout_esp8266.py`,
   `routes/esp8266/esphome.py`, `sonoff.py`, `helper.py`;
   `tools/repo/fault_verdicts.py` (`WHOLE_FLASH` by the kind's layout);
   `tools/espressif/emulator/esp8266/flash.py` (the flash's size and
   bekensim's id by layout; a donor whose file ends before its map does, its
   tail the S26R2's moved up; `sealed_for` and `chip_sealed` by size; the
   donor's seal not required to read back where its parameters are not in
   the file), `fault_suite.py` where it names the megabyte; their tests. No
   kind uses it yet: the S20's and the Dual R2's checks run again to show
   nothing moved.
4. **The ESP8266 installer reads the flash's map as it starts.**
   `firmware/helper/esp8266/main/layout_esp8266.[ch]`, `platform_esp8266.c`,
   its README; `tests/repo/test_esp8266_helper.py` and the host tests (map 2
   gives today's numbers; map 4 the parameters at 0x3FD000; another map
   reads and writes nothing; under eboot the chip's own size); the build,
   `update_firmware.py esp8266 bridge`, `artifacts/`; the tool's check of
   `/info` against the kind's layout, its refusal and the report's field,
   migration and alert; `helper_check.py` on both maps;
   `docs/espressif-research.md`, `CHANGELOG.md`. Then the proofs above.
5. **The scrub above the first megabyte.** `esp8266_scrub.py` (what is kept
   there, the rest erased, the last check), `tools/ewelink/firmware_findings.py`
   (a detector saying the calibration record's ten numbers),
   `docs/readouts.md`, tests: a made-up 4 MB copy with records above 1 MB
   comes out with none; one left raises `Missed`; a 1 MB copy is byte for
   byte what today's scrub gives.
6. **A meter on an ESP8266: the room counted in words, readings sent as
   text, and what the emulator cannot ask.** `tools/espressif/esp8266_identity.py`
   and `tests/repo/test_esp8266_identity_room.py` (words, a double three;
   every kind's bytes unchanged); `devices/shared-esphome/energy-totals.yaml`
   (the yearly total by a variable) with `tests/repo/test_esphome_shared.py`;
   `tools/ewelink/relay.py` (`reading` takes "230.08" as well as 23008);
   `fault_verdicts.py`, `esp8266/check.py`'s docstring,
   `tools/espressif/emulator/board.py` with `test_board.py`;
   `tests/autoflash/test_kinds.py` (what a kind made from the S20 may
   change: `layout`, `has_meter`). ESPHome rebuilt for no kind: the S61's
   and the others' configs include the yearly total as now, and a test holds
   their pins' inputs unchanged.
7. **Sonoff POW R2: Readout wanted.** `tools/autoflash/kinds.py`
   (`SONOFF_POWR2` from the S20's: `product` `POWR2` matched whole,
   `stock_model="PSC-B67-GL"`, Tasmota's template above on the Sonoff Basic
   module, `layout="esp8266-4m"`, `has_meter=True`, `esphome_saved_entities`
   as counted, taken out of `listed.json`); `flash.py` (`RELEASES`, the
   public flash in `DONORS`); `esphome.yaml` built and pinned,
   `esphome.md`; `devices/status.json` and the badge; the pages, README
   rows, `llms.txt`, `docs/readouts.md`, `docs/emulator.md`,
   `docs/adding-a-device.md` (an ESP8266 device on another size map; a kind
   with a meter the emulator cannot be), the emulator's README rows,
   `CHANGELOG.md`, the report schema; the tests a new kind touches (as the
   4CH R3's commit shows), with its template held to Tasmota's line.

## Checks and tests

- Unit tests with each commit, as above; `tests/run.py`, the linters and the
  oldest Python before any lands; each commit tested in a detached worktree.
- After commit 4, on test machines through `remote_tree.py`: `helper_check.py`
  on map 2 and on map 4; every ESP8266 kind's `emulator_check.py` on the new
  build; the ESP8266 fault suite's gate.
- After commit 7, `emulator_check.py sonoff-powr2`, on 3.7.1 and, in a tree
  of its own, on the public flash's own 3.5.0
  (`AUTOFLASH_ESP8266_EMU_STOCK_APP`): read out, the copy kept whole (4 MB,
  nothing above 1 MB but the map's last five sectors) and started on the
  chip it is sealed for, back online by itself; to Tasmota and back; to
  ESPHome and back; the identity kept each way; the button switching the
  relay on each firmware.
- **Mutations, each run once and recorded, each must fail:**
  - the installer taking the parameters at 0xFD000 on the map 4 copy (the
    published 5.0.0, sent with `AUTOFLASH_ESP8266_HELPER_BUILD`): the
    readout's wait for Sonoff's firmware fails (seen today as `fallback:
    none`);
  - the scrub's new rule keeping 0x103000 to 0x120FFF: `Missed`, nothing
    kept to send;
  - the test copy's seal made for a 2 MB chip's id: never online (seen);
  - the kind given `layout="esp8266-1m"`: the tool stops at `/info`'s size,
    Sonoff's firmware chosen again, nothing read;
  - the identity's room counted two words a double: the room's test passes
    a config whose record no longer fits, which the words' count fails;
  - the ESPHome's `uart` on GPIO1: the kinds' test of its pins against the
    template fails.
- The pages say only 3.7.1 and 3.5.0 were run, and that 3.7.0 is not
  published.

## What stays unproven

- **A real POW R2's flash above 2 MB**: its SDK parameters, its radio's data,
  and that its chip is 4 MB. The test copy's are the S26R2's, moved.
- **Its seal**: whether a real one's reads back under a MAC its flash holds.
  If not, the scrub zeroes its word (as it says it does) and the copy starts
  on no chip; and the way back holds a backup to the chip id the installer
  says, not to the factory record.
- **The meter, everywhere**: no firmware was seen reading a frame. Tasmota's
  and ESPHome's drivers are the ones the S60 and the POW Elite are checked
  with on an ESP32; on this chip, on this pin, nothing.
- **The calibration's arithmetic**, and whether every device's is within a
  few per cent of none.
- **What the records above 1 MB hold**: taken to be the energy history; the
  scrub does not need to know.
- **Why the frames fed once faulted Sonoff's firmware**: read from its code
  as the emulator's ROM leaving a pointer unset, not traced.
- **The relay, the LEDs, GPIO5, the live board**: the emulator has none. The
  board's ground being the live wire rests on Blakadder's and Tasmota's
  pages, not on a schematic.
- **3.7.0**, and any version between 3.5.0 and 3.7.1.
- **The installer under eboot on a device whose chip is larger than its
  map** (a 1 MB map on a 2 MB chip): the new build would take the chip's end
  for the parameters there. None is known among the kinds; decision 3.

## Safety, for its page

Before anything else on `devices/sonoff-powr2/README.md`:

- **The board is live.** Its low-voltage ground is the live wire, its pins
  and header with it: never a serial adapter, a probe or a sensor with the
  mains on (Blakadder's and Tasmota's pages; ESPHome's CSE7766 page says the
  same of the POWs).
- **15 A, 3500 W resistive** (Sonoff's page of 2021; Itead's of 2018 said
  16 A). The relay's part is not known.
- **A readout restarts the device twice**, into the installer and back, as
  `docs/readouts.md` says of every ESP8266 device. The installer switches no
  relay, and in the emulator one that was on stayed on; what a real relay
  does as the device restarts is not known, as the emulator keeps its pins
  through a restart. The read is four times an S20's in bytes. Have nothing
  connected that minds being switched off and on, and switch off a relay
  that eWeLink's inching would switch off by itself. What the device uses
  meanwhile is not counted; the readout writes nothing where Sonoff's
  firmware keeps its history.
- **Screw terminals**: "Lo-E-E-Li-N-N" on the R2, not the first POW's order
  (Blakadder's page).

## Decisions that are the maintainer's

1. **Whether the POW R2 waits for the installer's new build.** Recommended,
   and the default: yes. Commits 1 and 2 land now; the device stays listed.
   A kind today would send a real one an installer that cannot put Sonoff's
   firmware back.
2. **The meter in the emulator: left out and said, or a new image now.** A
   new image would need a control-port command feeding a UART, the ROM's
   UART record set up as a chip's is, and an outside meter in the device's
   supervisor: one image everywhere, for the POW R2, the POW R3 and the
   first POW's pulses if `--board` is done with it. Recommended, and the
   default: **left out now**, the image proposed as an issue of its own
   before any of the three wants testers. Readout wanted asks that the
   readout be proven, and it is the installer and the scrub that carry the
   risk here.
3. **Where the installer takes the flash's end from under eboot**: the
   chip's own size (this plan), or the tool telling it. Recommended: the
   chip's own, with the tool refusing a device whose `/info` does not agree
   with its kind. The other is a change to the write protocol.
4. **What the POW R2's ESPHome gives up for the identity's 4 bytes.**
   Recommended: the yearly total (Home Assistant sums it from the total).
   The others: the overload's saved value, or a shorter identity record for
   every ESP8266 kind (the soft AP's MAC is the station's with one bit set
   on every flash seen), which changes a format already written.
5. **The installer's version**: 5.0.0 again, or the next. 5.0.0 is on a
   pushed branch but in no release. Recommended: the next number, as it is
   pushed.
6. **Tasmota's module.** Recommended: the template's pins on the Sonoff
   Basic module, as every kind but those that need a module's driver; the
   CSE7766 driver goes by the pin.
7. **The rating on the page.** Recommended: Sonoff's later 15 A, with
   Itead's 16 A named beside it.
8. **If the conversion ways of the check cannot be made to pass on map 4.**
   Readout wanted asks only the readout. Recommended then: say so on the
   page and hold the status at listed until they do, rather than a check of
   its own with fewer ways.

## What the POW R3 can reuse (nothing is planned for it here)

- Commits 1, 3, 4, 5 and 6 whole, if its flash names map 4 too: not known,
  no flash of one is public. If it names map 2, it is a kind alone on top of
  commit 6.
- The page's warnings, the serial line's table, the calibration record (its
  1.2.1 has the same factory commands).
- Its update files are published (`FWSW_01P76OYO` 1.2.1, naming
  `PSF-P76-R3`). Tasmota 16.0.0's line for it
  (`{"NAME":"Sonoff POWR3","GPIO":[32,3072,0,3104,0,0,0,0,256,320,0,1,1,1],"FLAG":0,"BASE":43}`)
  differs from the POW R2's at GPIO12, 256 for 224, and frees GPIO15 to
  GPIO17: its relay is not the R2's, to be read then.
- `PSF-X67` 3.6.4 (`FWSW_01P761MB85`) is the same family; its name suggests
  a 1 MB device (inferred from the name alone).

## How large

Against a kind like the MINI's (one commit: a kind, a config, pages, tests,
two check runs): about five times. The kind itself is the MINI's size plus
a meter's ESPHome. The rest is the route's: a layout (a day's reading for a
dozen places), the installer's new build with every ESP8266 kind's check run
again (the long pole: 23 kinds today, two emulators each), the scrub's
rule, and the meter's three small places.

# Sonoff B1 (product `B1`, firmware model `PSF-BLB-GL`): the plan to Readout wanted

Planned 29 December 2026, on `main` at fd94903d5. Issue: fw-liberator-xq7.41.
Nothing was changed in the repository. What follows was read from its code and
documents, from Sonoff's published update file and from the sources named, and
tried in the ESP8266 emulator on a test machine with a prototype kept outside
the repository (its patch, the trials' scripts, in `scripts/`, and their
logs, in `evidence/`, are not attached).

## The result in brief

**Three small commits: one question more in `relay.answers`, a light step in
the ESP8266 check that reads the light's two pins, and the kind with its
ESPHome and pages.** No new emulator image, no new installer build, no change
to a route, no new field on `Kind`.

- With a prototype kind (made from the S20's, `sonoff_keeps="record"`, no
  `sonoff_from`, no relay, Tasmota's Sonoff B1 module) and `relay.answers`
  asking a light to keep its `state` as it reported it, **`emulator_check.py
  sonoff-b1` ran whole on `main`, exit status 0, all five results passing**:
  read out, back online on 2.6.0 by itself, the kept copy started on the chip
  it is sealed for; to ESPHome and back; to Tasmota and back, each way back
  ending "back in the eWeLink app" (seen, 29 December).
- **Without that question the same check fails on each way back**: Sonoff's
  firmware is written and starts, and the run stops at R2, "on your Wi-Fi but
  not in eWeLink" (seen, section 7). The readout itself passes without it on
  today's `main`: it takes the device for back by eWeLink's LAN port, which
  2.6.0 opens in the emulator.
- **2.6.0 starts once and stays up on the 1 MB test copy** (seen: 15 minutes of
  the device's time after a power cycle, no restart). Unlike the POW's 2.6.1,
  it needs no larger chip.
- **The light can be seen switched with no new image**: the two pins its LED
  driver chips are on, sampled on the emulator's control port from inside the
  device's container, moved at every switch on Sonoff's 2.6.0, Tasmota and
  ESPHome, and no other pin did (seen). What the frames say cannot be read
  that way: the plan says so, and gives the case for an image that could.
- **Sonoff's own 2.6.0, Tasmota's driver and ESPHome's page agree on the
  order of the five channels** (section 1): 2.6.0 keeps them in its flash in
  the order Tasmota sends them.
- **Not known, and no emulator can say:** a real B1's flash and the size map
  its boot header names (no B1's flash is public), what eWeLink itself does
  with the question, and what a real bulb shows while it is read out.

## 1. What was found, and from where

### Its firmware

| | | How sure |
|---|---|---|
| Build | `FWLED-LB85`, 2.6.0, both slots 420,164 bytes; `SDK ver: 2.2.0(f28eaf2) compiled @ Feb  6 2018`; "need boot 1.4+" | read in the file |
| Published | `eWeLink_B1_(FWLED-LB85)_ESP8266_v2.6.0_user1.bin` and `_user2.bin` in FlashDumps, already pinned in `flash.RELEASES` under `PSF-BLB-GL`, byte for byte eWeLink's offer (docs/espressif-research.md, "The B1's build") | in the repository |
| An earlier version | **none public.** FlashDumps' whole file list was searched at the pinned commit (4d355660) and at its newest (bac3548c) for `B1`, `LB85`, `BLB`, `FWLED` and "bulb" among its ESP8266 and eWeLink files: the two 2.6.0 files and nothing else, and no whole flash of a B1 | searched; other sites not |
| Model it names | none in the app: the device's record names `PSF-BLB-GL`, so the test copy's record does (as the POW's) | seen |

### Its flash, the size map, its layout

- **No real B1's boot header has been seen.** The update file's own header
  (`ea 04 00 01`) says nothing a device goes by: the SDK reads the size map
  from the boot header at 0x0, which only a whole flash holds.
- **Inferred: size map 2, 1 MB (512 KB + 512 KB), the layout `esp8266-1m`,
  the S20's.** It rests on: the chip being an ESP8285, which has 1 MB of flash
  inside it (CNX Software's teardown; Tasmota 16.0.0's module comment "Sonoff
  B1 (ESP8285 - my9231)", in its list of 1 MB ESP8285 modules; ESPHome's page
  for the MY9231, whose B1 example is `board: esp01_1m`); and on 2.6.0 itself,
  which keeps everything it writes below 0x80000 beside the SDK's own sectors
  (seen in the emulator's flash journal: 0x78000 to 0x7A000, 0x7C000 to
  0x7E000, 0x7F000, and 0xFD000 to 0xFF000, the last three placed by the
  header). Strong, not seen.
- **A real one laid out otherwise is turned down safely**: the installer has
  maps 2, 3 and 4, and `laid_out` (`routes/esp8266/helper.py`) refuses a flash
  the kind's layout does not fit before anything is read, Sonoff's firmware
  chosen again, the report naming the map (shown on the POW, 0a99ef6e4).
- **It stays up on 1 MB** (seen: `esp8266-emu.sh flash --model PSF-BLB-GL`,
  then `--fresh device`; online once; switched off and on once by hand; 918 s
  of the device's time later still up, `resets=0`, two `jump to run user1` in
  all, one for each power-on). So no entry in `flash.CHIPS`.

### Its settings

- **Its Wi-Fi and identity: Sonoff's earlier record**, as the POW's
  (`esp8266_record.py`): 376 bytes at 0x78000 or 0x79000, the byte at 0x7A000
  naming the live one (seen written). The installer, the scrub and the way
  back read and write it since fw-liberator-xq7.50, and `helper_check.py
  --only record` already runs on this very build. The kind says so with
  `sonoff_keeps="record"` and `sonoff_from=()`, nothing else.
- **Its light: a record of 20 bytes at 0x7C000 or 0x7D000, 0x7E000 naming the
  live one** (seen; the POW's meter record is at the same place, laid out its
  own way). Set to channel0 30, channel1 40, channel2 50, channel3 60 and
  channel4 70 as the app sets them, it held, from byte 8, six 16-bit numbers:
  `30, 40, 0xFFFF, 60, 50, 70`. With SonoffLAN's names for eWeLink's channels
  (5f376c25, `light.py`, `XLightB1`: 0 cold white, 1 warm white, 2 red, 3
  green, 4 blue) that is **cold, warm, none, green, red, blue**.
  Its first word is 1 as the firmware starts and 0 a few seconds on, written
  each time: read as a count of starts (a B1 is paired by switching it off and
  on), not shown to be. Bytes 4 to 7 were never seen set.
- **A colour change is written at once** (the sector that is not live erased
  and written, then 0x7E000); **on and off are not written at all** (seen).
- **As the power returns it is on, in the colour it last had**, whether it was
  on or off before (seen: switched off, power cycled, its first report
  `"state": "on"` with the channels last set).
- **What it reports:** `fwVersion`, `rssi`, `staMac`, `channel0` to
  `channel4`, `state`, once, as it comes online. No `switch`, no `sledOnline`,
  and nothing after an app changes it. Channels never set read "65535", the
  erased flash: the test copy starts so, which nothing here reads.
- **What it answers** (each sent as the app sends it, through the stub;
  `scripts/b1_trial.py`): error 0 to every update tried, known to it or not:
  `state`, the channels, `sledOnline` (it saves its settings record for it,
  0x78000 then 0x7A000, though it reports none), `switch`, an empty one and a
  made-up name (nothing done, nothing written for the last three). To
  `uiActive` set over the API it answers error 0 and sends nothing.
- **Other pins:** on 2.6.0 GPIO12, 13 and 14 are outputs; 13 never went high
  (its build's LED line, read so; a B1 has no LED of its own by its sources).
  On Tasmota and on this ESPHome only 12 and 14 are.

### Its pins: from sources, and seen followed

| Pin | What | Sources |
|---|---|---|
| GPIO12 | MY9231 data (DI) | Tasmota 16.0.0 `tasmota_template.h`, module `SONOFF_B1` ("GPIO12 my9231 DI"); Blakadder's `sonoff_B1` (30d9c9b1), `GPIO` code 143 at GPIO12; ESPHome's MY9231 page, "Sonoff B1 configuration example" (`data_pin: GPIO12`) |
| GPIO14 | MY9231 clock (DCKI) | the same three (`GPIO14 my9231 DCKI`; code 144; `clock_pin: GPIO14`) |
| GPIO0 | a pad on the board, no button | Tasmota's module names it Button1 ("GPIO00 Pad"); Blakadder's page says it is a test point held to ground to program the bulb |
| GPIO1, 2, 3 | pads | Tasmota's module leaves them to the user |

Two MY9231 chips in a chain, three channels each, 8 bits a channel (Tasmota's
`xlgt_02_my92x1.ino`; ESPHome's page: `num_channels: 6`, `num_chips: 2`,
`bit_depth: 8`). No relay, no button, no LED, no meter.

**Seen in the emulator, on all three firmwares:** only GPIO12 and GPIO14 moved
as the light was switched or its colour set, and neither moved otherwise. That
shows each firmware drives those two pins, which is what the sources say a B1
has; it is no check of a board. Three sources agree, and this project checked
none on a bulb: enough for Readout wanted. Blakadder's page records the colours
tried on a B1 with Tasmota 5.9.1 in November 2017, on these pins.

### The order of its channels

| | Sent first to last | From |
|---|---|---|
| Sonoff's 2.6.0 | cold, warm, none, green, red, blue | its light record (above): inferred to be the order sent, not seen on the pins |
| Tasmota 16.0.0, module Sonoff B1 | `duty_w, duty_c, 0, duty_g, duty_r, duty_b`: cold, warm, none, green, red, blue | `xlgt_02_my92x1.ino`, `LightMy92x1Duty`, model 1; Blakadder's page has the fourth pair of `Color`'s digits cool and the fifth warm |
| ESPHome 2026.10.0 | channel 0 is sent last (`my9231.cpp`: `index = num_channels - channel - 1`): 5 cold, 4 warm, 3 none, 2 green, 1 red, 0 blue | ESPHome's page for the component has exactly these numbers for a B1 |

All three the same. On Tasmota this order is the driver's only on its **Sonoff
B1 module** (`SONOFF_B1 == module_type`): on any other module the same two
pins give the driver's third table (red, green, blue, three whites) and a
light of four channels. So the kind's template is on that module
(`tasmota_base`, 26), as the L1's is on its own.

## 2. Telling that a B1 is back on Sonoff's firmware

`relay.answers` asks for readings over eWeLink's API (`uiActive`), and where
no report follows asks the device to keep its LED's setting as it last
reported it. 2.6.0 sends no report for the first and has reported no
`sledOnline` for the second, so the tool takes a B1 that is online for one that
is not.

Where that bites on today's `main` (seen, 29 December, the prototype kind with
`relay.py` as it is):

- **Going back to Sonoff's firmware (R2) stops.** `arrival.wait_for_sonoff`
  wants the device seen on the Wi-Fi *and* answering through eWeLink:
  "Sonoff's firmware answered on your Wi-Fi after 11s", then, four minutes on,
  "Sonoff's firmware is on your Wi-Fi but not in eWeLink: let the device reach
  the internet, switch it off and on, and check the eWeLink app". The device
  was online at its stub throughout.
- **A readout passes**, as `arrival.sonoff_answers` first tries eWeLink's LAN
  port (8081), which 2.6.0 opens in the emulator: "It is back on its Sonoff
  firmware" 8 s after the restart, nothing asked of eWeLink. Where a real B1
  has that port closed, the readout falls back to the same question and
  would wait, then ask for a power cycle, as the issue recorded on 24 December.
- **`arrival.still_on_sonoff`** and the sources' "is it running Sonoff's"
  (`routes/source.py`) fall back to it the same way.

### What was tried on 2.6.0 (`scripts/b1_trial.py`, `scripts/b1_fade.py`)

| Asked | Its answer | Its flash | Its light's pins |
|---|---|---|---|
| keep `state` as reported (on, while on) | error 0 in 0.1 to 0.2 s | nothing written | frames for 0.48 s, **every one the frame it already shows** |
| keep `state` as reported (off, while off) | error 0 | nothing written | frames of zeros for 0.48 s |
| `state` changed | error 0 | nothing written | a fade of 0.48 s |
| an update with no params | error 0 | nothing | none |
| a made-up name | error 0 | nothing | none |
| `sledOnline` it never reported | error 0 | settings record saved | none |

How "the frame it already shows" was told without reading a frame: with every
channel at 255 a frame keeps the data pin high, and a frame of zeros leaves it
low but for the latch pulses. The data pin's share of the samples with either
pin high, in ten equal parts of the half second: **all ten at 100 %** when
told on while on (three times, 170 to 177 samples each); all ten low (0 to
40 %) when told off while off; falling through the parts for on to off, rising
for off to on. So no dip and no step: nothing to see. Seen so, not decoded.

### The design: one more setting it is asked to keep

`answers` already has the right idea: *ask the device to keep something as it
last reported it*, and take its own answer for it being there. The general
form is a short ordered list of settings that are safe to send back, the first
the device's record holds being the one asked:

```python
# What a device is asked to keep as it last reported it, where asking for its
# readings brought no report: the first of these its record holds. Each is
# what the app itself sends, and changes nothing it shows: its LED's setting
# (Sonoff's firmware saves its settings again for it), then a light's state
# (a B1's 2.6.0 sends its driver the frame it already shows, and writes nothing).
KEPT_AS_REPORTED = ("sledOnline", "state")
```

and in `ask`: the first `name` of them whose value in the record is `"on"` or
`"off"`, `command(ws, device, {name: value})`; none, `False`. One loop in place
of the two lines there now.

**What it means for existing kinds: nothing, by construction.** A device that
reports from `uiActive`, or refuses it, never reaches the list. One whose
record holds `sledOnline` is asked exactly what it is asked today, and `state`
is never sent to it, whatever else its record holds. Only a device that today
is taken for *not answering* and whose record holds a `state` of on or off is
asked anything new: of the kinds, the B1 alone. `relay.py` is shared, so every
family gets it at once.

**Why not the other candidates:**

- *An update with no params, or a name no firmware knows.* 2.6.0 answers both
  and does nothing at all, which is better still. But what eWeLink itself does
  with either is not known (it answers a `uiActive` on the app's socket itself
  and passes nothing on: docs/cloud-stub.md), nor what each other firmware
  does. A `state` is what the app sends a bulb all day.
- *`sledOnline` where none was reported.* It would set something, and makes
  the firmware save its settings.
- *A relay's `switch` as reported.* The same idea would serve a relay that
  reports no LED setting, but no kind needs it, and a race there switches a
  load (question 2).
- *eWeLink's own answer to the API call.* On the stub it is the device's; on
  eWeLink it was error 0 for a device that answered, and what it is for one
  gone silent has not been seen.

**The race.** Between reading the record and the answer, a second or so, a
person who switches the bulb the other way in the app has it switched back.
The LED question has the same window. It is asked while the tool waits for a
device it has just restarted.

**How long.** Each asking first waits `READING_WAIT` (10 s) for readings that
do not come, as on every firmware with no meter.

## 3. A kind that is a light: what assumes a relay, a button or a load

The L1 (bdbf714f4) is already a kind with no relay and no button, so most of
this is done. How kinds say it: `has_relay` (a field), and the buttons, relays
and switches by their codes in `tasmota_gpio`, read by `board.inputs` and
`check.relay_pins`. Searched: `has_relay`, `serial_light`, `buttons`, and what
the tool says on screen of a relay, a button, a socket or a load.

| Where | What it assumes | For the B1 |
|---|---|---|
| `report.checks_apply`, `end_of_run_checks`, `wait_until_online` | a relay to switch, through each firmware or eWeLink | `has_relay=False`: no relay check, a Checks line only for its release, as the L1 |
| `routes/beken/arrived.py` | ESPHome's relay answering | `has_relay` again |
| `relay.answers` | readings or an LED setting | **section 2: the one change to the tool** |
| `sonoff_kept.py` (inching, interlock, motor) | a relay's settings to carry | `inching=""`: nothing is read off the device (as the POW) |
| `check_way`: the button's presses | a button that switches a relay | skipped for a kind with no relay; its template names no button |
| `check_way`: the light step | a chip on the serial line (`serial_light`) | **section 4: the step taken for a light on its own pins too** |
| `switch.py` (`esp8266-emu.sh switch`) | a `switch` | **`state` where the device's record holds one and no `switch`** |
| the stub's account record | a made-up `switches` for a record with no relay state | **left out where the record holds a `state`**: a B1's real record has none, and `relay.switch_params` would take it for a list of outlets |
| ESPHome: `relay.yaml`, `status_led` | a relay, an LED | neither included; `test_esphome_shared.py` already leaves a light's `restore_mode` its own |
| `esphome_saved_words` | a relay's four | a light's twelve, as the L1 |
| what the tool says on screen | "switch it off and on" | true of a bulb at its wall switch; no line names a relay, button or socket for a kind without a relay |
| pages (`test_device_pages.py`) | rows `Relay`, `Meter`, `Button` | "none", as the L1's |

**The smallest clean way: no new field.** A light on driver chips at its own
pins is said by its template, as a relay is: Tasmota's codes for the MY92x1's
data and clock pins (3008 and 3040 in 16.0.0, `GPIO_DI` and `GPIO_DCKI`).
`check.light_pins(kind)` reads them as `check.relay_pins` reads relays, and
the kind is a light where it has both. `serial_light` stays what it is, the
L1's.

## 4. The emulator check: seeing the light switched

### What can be observed on the image as it is

| | What it gives | Enough for |
|---|---|---|
| The control port's `outputs`, one look for each `docker exec` (`fault_suite.PinLooks`, about 0.15 s a look) | a level now and then | nothing: a frame lasts 2 to 4 ms and both pins rest low |
| The same command asked over and over on one connection from inside the device's container (200 to 3000 looks a second, by how busy the computer is) | which pins were seen high, and when | **that the two pins moved at a switch and no other did** |
| The firmware's own word | Tasmota's `Power1`, ESPHome's `/light/Light`; Sonoff's 2.6.0 says nothing after a change, only error 0 to it | that the firmware took the switch |
| The serial output | nothing of the light | - |

Seen with such looks (`scripts/b1_page.py`, `scripts/b1_trial.py`):

| Firmware | A switch | Looks with a pin high |
|---|---|---|
| Sonoff's 2.6.0 | frames for 0.48 s, a fade or the same frame again | 72 to 177 at each of 10 |
| Tasmota 16.0.0 | one frame, about 2 ms | 2 to 6 at each of 8 changes; none when told what it already was |
| ESPHome 2026.10.0 | a fade of 0.7 s (its 1 s transition), or one frame with none | 158 to 164 at each of 3; 3 to 4 at each of 3; none when told what it already was |

Never another pin high; outputs enabled were 12 and 14 on Tasmota and ESPHome.

### The step

On a kind whose template has both MY92x1 pins, on every firmware a way ends
on (`LIGHT_FIRMWARES`), as the serial light's step:

1. The light is switched off, on, off and on (`emulator_check.LIGHT_SWITCHES`,
   reused), through Tasmota's or ESPHome's page (`Device.switch_light`,
   reused) or, on Sonoff's, as its app does (`esp8266-emu.sh switch`).
2. Around each switch the device's pins are looked at from inside its
   container for a few seconds (`esp8266-emu.sh pins SECONDS`, new: `pins.py`,
   which prints how many looks it made, the pins seen high and the pins seen
   to change).
3. **Each of the last three, which are changes whatever the light was, must
   move the data or the clock pin** (Tasmota and ESPHome send nothing for a
   switch to the state they are in: seen). One that moved neither is tried
   again as a pair, the other way and back, at most `LIGHT_TRIES` times: one
   frame can fall between two looks on a busy computer, and a firmware that
   sends none never shows any. The quick switches of the serial step
   (`LIGHT_QUICK`) are not made: they ask whether a line is lost, and no line
   is read here.
4. **Over the step both pins must have moved, and no other output pin.**
5. On Tasmota and ESPHome the firmware must then say the state it was last
   switched to (`Power1`; `/light/Light`'s `state`).

PASS line: "its driver's two pins moved at each switch, and no other".

**What that shows:** each firmware the tool installs runs a light on the
kind's two pins and nothing else, and switches it when asked through the way
its owner will use. **What it does not:** what a frame says, so not which
channel is which, nor that data and clock are not swapped, nor any level of
light. Those rest on section 1's sources and on unit tests that hold the
template and the ESPHome config to them. Each page says so.

### Is a new image needed? No. The case for one, and the alternative

An MY9231 inside bekensim for the ESP8266 (a `--board` entry: the chain
clocked from the two pins, its six duties answered on the control port) would
read every frame: the order of the channels on all three firmwares, a fade's
steps, the colour a firmware restores. It would close "not shown" above. It
costs a patch to bekensim, **a new image on every machine and for every
session, and every earlier proof on another image's bytes**, for a device
whose status needs none of it: pins for a readout may even be inferred, and
the three sources agree on the order. **Recommended: no image now.** The
alternative, if frames are ever wanted: one image that adds the MY9231
together with the meters the POW, POW R2 and POW R3 would use, proposed as an
issue of its own (question 4), so that one new image serves all of them.

## 5. Its Tasmota and its ESPHome

### Tasmota

```python
tasmota_gpio=(0, 0, 0, 0, 0, 0, 0, 0, 3008, 0, 3040, 0, 0, 0)   # GPIO12 MY92x1 DI, GPIO14 DCKI
tasmota_base=TASMOTA_B1                                          # 26, Tasmota's Sonoff B1 module
tasmota_options=("LedTable 0", "PowerOnState 1")
```

- **The module's own pins but for its pads**: Tasmota's module also names
  GPIO0's pad a button and leaves GPIO1 to 3 to the user. A bulb has nothing on
  them, a button on a floating pad is no use, and the check presses what a
  template calls a button. The kind's comment says so.
- **`LedTable 0`**: Blakadder's template gives it (`"CMND":"LedTable 0"`): the
  chips correct for the eye themselves, and Tasmota's own table on top dims
  the low end twice.
- **`PowerOnState 1`**: on as the power returns, as on Sonoff's firmware.
  Tasmota's default (3) keeps a bulb that was switched off in an app dark when
  its wall switch is used (seen in the emulator both ways: off, power cycled,
  `POWER` `OFF` with 3 and `ON` with 1, the colour kept each time).
- Both are given and read back by `give_kind_settings`, which the ESP8266
  route already runs (seen: `LedTable` `OFF` after the prototype's conversion).
- **Seen on the prototype:** `Module` `Sonoff-B1`, the template as given,
  `Color` of ten digits (five channels), one frame on GPIO12 and 14 at each
  change, the Sonoff identity in `Rule3`. After a conversion it is off (with
  `PowerOnState 1` it comes on) at Tasmota's first colour, a dim white
  (`1A1A1A0000`): the page says to set a colour once (question 5).
- Tasmota's standard build has the driver (seen). Lite goes on first and takes
  the full build as its own update, as on every ESP8266 kind; whether lite has
  the driver was not looked at, and nothing depends on it.

### ESPHome (`devices/sonoff-b1/esphome.yaml`; the prototype's is `scripts/esphome.yaml`)

Laid out as the L1's, with these its own:

- `board: esp01_1m`, `restore_from_flash: true`; the shared `base` and
  `wifi-esp32`; no `relay.yaml`, no `status_led`, the logger left on its
  serial port (nothing is on it).
- `my9231:` `data_pin: GPIO12`, `clock_pin: GPIO14`, `num_channels: 6`,
  `num_chips: 2`, `bit_depth: 8`; five `output`s: blue 0, red 1, green 2, warm
  white 4, cold white 5.
- `light:` `platform: rgbww`, named `Light` (the check finds it by that name),
  6500 K and 2800 K as ESPHome's page gives them, `color_interlock: true`
  (white or colour, never both, as Sonoff's app has it), and
  **`restore_mode: RESTORE_AND_ON`: on as the power returns, in the colour it
  last had**, as Sonoff's firmware.
- It saves its light alone: twelve words, as the L1's
  (`esphome_saved_words=12`).

**Seen on the prototype**, built with `update_firmware.py esphome 2026.10.0
--device sonoff-b1`: 456,752 bytes, ending at 0x70000, 69,632 bytes to spare in
front of user2. Installed by the tool; on at its first start, both whites
full; only GPIO12 and 14 outputs; frames at each change; set to a colour,
switched off, left 70 s, power cycled: **on again in that colour**.

**That it comes back as it was** is so on all three, in the emulator: on, in
its last colour. On ESPHome a colour set less than `flash_write_interval`
(60 s, the shared base's) before a power cut is the one before (question 3).

## 6. How behaviour stays the same across chips and firmwares

- **`relay.answers`** is one function for every family and both a conversion
  and a readout (`arrival.answering`, `report.wait_until_online`). No family's
  code changes. Unit tests hold that a device asked today is asked the same;
  one check for each family that ends on Sonoff's firmware is run again
  (step 1).
- **The light step** is `check_way`'s, the Beken suite's, which every bekensim
  suite runs. The Beken suite's own `LIGHT_FIRMWARES` stays empty and the
  ESP32's check switches no light: the tests that hold "no kind of this family
  has a light" are widened to a light on pins, so a kind of another family
  that gets one fails there until its suite has the step.
- **The three firmwares** are switched and judged by the same step, in the
  same order, with one PASS line.
- **Lights behave alike**: the L1 and the B1 are both found by `/light/Light`
  and `Power1`, and both save their state. They differ in `restore_mode`
  (the L1's chip keeps its own state; a bulb is switched at the wall), said
  beside each.
- **No visible change for any kind**: no screen text, prompt or report field
  changes.

## 7. The steps, by commit

Each is one commit that passes `tests/run.py` and the linters alone, tested in
a detached worktree. Machine time is for a computer with a core free for each
emulator; a check uses two.

### Step 1. A device with no readings and no LED setting is asked to keep its light's state

*Small: about ten lines and their tests. `Changelog: none` (no kind is
affected until step 3).*

- `tools/ewelink/relay.py`: `KEPT_AS_REPORTED` and the loop (section 2);
  `answers`' docstring.
- `tools/ewelink/stub_cloud/stub_server.py`: the account's record gets no
  made-up `switches` where what the device reported holds a `state`.
- `docs/cloud-stub.md` ("The readings"), `docs/espressif-research.md` ("The
  B1's build": "cannot yet tell" becomes what is asked, and what 2.6.0 does
  for it, section 2's table).
- Unit tests, `tests/ewelink/test_relay.py`, by the constant's own names:
  - a record with a `state` and no `sledOnline`: asked `{"state": <as
    reported>}`, for on and for off, and its error 0 is the answer;
  - a record with both: asked `sledOnline` alone, `state` never sent (the
    existing kinds' case, with the messages sent compared whole);
  - a device that reports from `uiActive`, or refuses it: nothing else sent;
  - a `state` that is neither on nor off (a number, missing, `None`): nothing
    sent, `False`;
  - the device silent to the `state` question: `False`; eWeLink not reached:
    `None`; outside a turn: refused (`may_send`), as today.
  `tests/ewelink/stub_cloud/`: a record reporting `state` lists no `switches`
  or `switch`; one reporting neither still gets the stand-in.
- Proofs, each `emulator_check.py KEY`, exit status 0: `sonoff-s20`
  (ESP8266), `sonoff-basic-1gs` (Beken: the firmware the LED question was
  made for) and `sonoff-s60` (ESP32-C3), to show nothing moved. About 25 to 45
  minutes each, two emulators each, side by side.
- Shown to fail: step 3's first mutation (the kind without this step).

### Step 2. Emulator check: a light on driver chips at its own pins is switched on every firmware

*Medium: about 120 lines and their tests. `Changelog: none`. No device has it
yet, as a6d36d21b had none.*

- `tools/espressif/emulator/esp8266/pins.py` (new, executable): the device's
  output pins looked at on its control port, over and over on one connection,
  for SECONDS; prints the looks made, the pins seen high and the pins seen to
  change, as masks. `esp8266-emu.sh pins SECONDS` runs it in the device's
  container, as `switch` runs `switch.py`; its usage text.
- `tools/espressif/emulator/esp8266/switch.py`: `{"state": word}` where the
  device's record holds a `state` and no `switch`, else `{"switch": word}`.
- `tools/espressif/emulator/board.py`: `MY92X1_DI, MY92X1_DCKI`, Tasmota's
  codes, beside `RELAY1`.
- `tools/espressif/emulator/esp8266/check.py`: `light_pins(kind)` (both pins,
  from the template, or none); `has_light(kind)` (`serial_light` or
  `light_pins`); `light_problem` goes by which: the serial one as it is, the
  pins one section 4's step (`pins_light_problem`, with `LIGHT_TRIES` and the
  seconds looked); `LIGHT_SWITCHED`, each one's PASS words; the module's
  docstring.
- `tools/repo/emulator_check.py`: `Device.light_state()` (Tasmota's `Power1`,
  ESPHome's `/light/Light`), and the judging of looks as a function of its
  own beside `light_problem`, given the looks, so that it is tested without an
  emulator; its `--help`.
- `tools/beken/emulator/fault_suite.py`: `check_way` asks
  `suite.has_light(suite.STATS_DEVICE)` and prints `suite.LIGHT_SWITCHED`;
  the Beken suite's own `has_light` is `serial_light` (no Beken kind has
  either; a comment says why its `LIGHT_FIRMWARES` is empty).
- `tools/espressif/emulator/esp8266/README.md` ("The check"; a line under
  "Known gaps": no LED driver chip, so no frame is read), `docs/emulator.md`,
  `docs/adding-a-device.md` ("An ESP8266 device": a light on driver chips at
  its own pins is its template's two pins on Tasmota's module for it; "The
  tool cannot yet describe it": the check that reads it).
- Unit tests:
  - `tests/espressif/emulator/esp8266/test_check.py`: `light_pins` of a
    template with both codes, with one (none: a kind with half a driver is no
    light), with neither; no kind today has any, the L1 still `has_light`;
    the step passes on looks that move both pins; **fails** where a switch
    moved neither after `LIGHT_TRIES`, where only one of the two ever moved,
    where another output pin moved (named), where the firmware says another
    state than switched to, where the request never got through, where the
    looks could not be made; a switch missed once and seen on the next try
    passes;
  - `test_pins.py` (new): the masks from a made-up control port's answers; a
    port that closes;
  - `test_switch.py`: `state` for a record with one, `switch` for the L1's;
  - `test_esp8266_emu_sh.py`: `pins` in the usage and run in the container;
  - `tests/repo/test_emulator_check.py`: the looks' judge; `light_state` on
    each firmware's answers, and on none;
  - `tests/beken/emulator/test_fault_suite.py`: `check_way` runs the step for
    a suite whose kind `has_light`, by its `LIGHT_FIRMWARES`; no Beken kind
    has a light of either sort; the ESP32's the same, in the test that
    holds it today (`tests/repo/test_emulator_check.py`).
- Proofs: `emulator_check.py sonoff-l1`, exit status 0 (the serial step moved
  into a branch: 35 minutes, two emulators); `sonoff-s20` once.
- Shown to fail: step 3's mutations of the light.

### Step 3. Sonoff B1: Readout wanted

*Medium: the kind, its ESPHome and the one image built, the pages, the
proofs. One commit, as the POW's (0a99ef6e4) and the L1's (bdbf714f4).*

**The kind** (`tools/autoflash/kinds.py`)

- `TASMOTA_B1 = 26`, with its line in the comment on modules (the MY92x1
  driver takes its B1 channel order from the module alone).
- `SONOFF_B1`, made from the S20's: `key="sonoff-b1"`, `name="Sonoff B1"`,
  `short="B1"`, `product=re.compile(r"B1")` (matched whole: never `CAM-B1P`,
  `B1R2`, `B02-BL`), `stock_model="PSF-BLB-GL"`, `example_product_model="B1"`,
  the template, module and options of section 5, `has_relay=False`,
  `esphome_saved_words=12`, `sonoff_from=()`, `sonoff_keeps="record"`,
  `inching=""`; in `EVERY`. Its comment: what each rests on; that no B1's
  flash was seen and the kind claims the S20's layout by its chip; that its
  template is the module's but for the pads; why each option.
- `flash.py`: only the comments that say the B1's model is "no kind's yet"
  (and `helper_check.py`'s, if it says so). `RELEASES` has the model; no
  donor; no `CHIPS` entry.
- `devices/status.json` (`readout-wanted`), `tools/repo/device_status.py`,
  `devices/listed.json` (its entry out), `tools/repo/report_schema.py` run
  again (`website/api/report-schema.json`).

**Its ESPHome**: `devices/sonoff-b1/esphome.yaml` written whole first (section
5), then `update_firmware.py esphome 2026.10.0 --device sonoff-b1` and
`update_firmware.py inputs`: `artifacts/esphome-sonoff-b1-imprintable-2026.10.0-1.bin`,
`firmware.json`, `SHA256SUMS`, `artifacts/README.md`, `NOTICES.md`,
`.gitignore`'s exception.

**Unit tests**

- `tests/autoflash/test_kinds.py`: told apart by its product alone, both ways
  (`B1`, `b1`; not `CAM-B1P`, `B1R2`, `B1 R2`, `B02-BL-A60`, `B05-B`, `L1`;
  a `B1` on another firmware model is not on its kind's); what it may change
  from the S20's (`tasmota_gpio`, `stock_model`, `tasmota_base`,
  `tasmota_options`, `has_relay`, `esphome_saved_words`, `sonoff_from`,
  `sonoff_keeps`); its template is Tasmota's module's two driver pins, on
  module 26, with no button, relay or LED code, and its two options; its
  ESPHome is on its template's pins (data, clock, six channels, two chips,
  the five outputs' numbers, the light named `Light`, `RESTORE_AND_ON`, no
  relay and no `status_led`); **only a kind on the B1 module has MY92x1
  pins, and it has both** (beside the L1's and the bridge's tests);
  `SonoffKeepsTests`: the kinds that keep the record are the POW and the B1,
  named by what they share; `TooOldTests`: none of its versions is too old.
- `tests/autoflash/routes/esp8266/test_stock.py`, `test_readout_esp8266.py`,
  `test_readout.py`, `tests/espressif/test_flash_readout.py`,
  `tests/ewelink/stub_cloud/test_firmware.py`: the B1 in each list of ESP8266
  kinds by product; a B1 on 2.6.0 is read, not turned down.
- `tests/espressif/emulator/esp8266/test_flash.py`: its release, the default
  donor, on no larger chip; `test_check.py`: no buttons, no relay,
  `light_pins` 12 and 14; `tests/espressif/emulator/test_board.py`.
- `tests/repo/test_esphome_shared.py` (a second light; no relay file),
  `test_esp8266_identity_room.py` (twelve words: a light with
  `RESTORE_AND_ON` saves its state as one with `RESTORE_DEFAULT_OFF` does),
  `test_device_pages.py`, `test_device_status.py`, `test_listed_devices.py`,
  `test_report_schema.py`, `test_site.py`, `test_firmware_names.py`,
  `test_layout.py`, `docs/device-research.md`'s test.

**Pages**

- `devices/sonoff-b1/README.md`, rewritten as the L1's is laid out: where it
  stops (eWeLink offers nothing after 2.6.0, which the tool now reads; no real
  one read or converted; **its flash's layout is not known and what the tool
  does with another**; back to Sonoff's firmware from its own backup alone);
  **what you will see**: the bulb is restarted twice in a readout and comes on
  at the end in its last colour, even if it was off, as after any power cut;
  what it shows while the installer runs is not known; the device and its
  table (chip, flash, stock model, product model, LED driver and pins, no
  relay, button, LED or meter); the sources; what stays with Sonoff's
  firmware (scenes, timers, the app's effects); on Tasmota the first colour is
  dim, and seven quick switchings at the wall reset Tasmota's settings, the
  kept Sonoff identity with them; that the B1 R2 is the same to program by
  Blakadder's page and what eWeLink calls one is not known.
- `devices/sonoff-b1/esphome.md` (what it reports, where it sits, the order of
  the channels, the 60 s), `devices/sonoff-b1/research.md` (sections 1, 2, 4
  and 5 here with their trials and method; the light record; what the check
  showed and did not; the questions still open), listed in
  `docs/device-research.md`.
- `devices/README.md`, `README.md` (its row out of the listed table, into the
  kinds'), `website/public/llms.txt`, `docs/espressif-research.md` ("The B1's
  build": its settings, its light record, what it answers; "Sonoff's earlier
  record": a second kind keeps it; the table of versions), `docs/emulator.md`
  (the line that says no device of the tool's has this build),
  `docs/readouts.md` and `docs/what-happens.md` where they name the POW as the
  one kind on the earlier record, `docs/adding-a-device.md` (a second example
  beside the POW's), the emulator's README (a row a run), `CHANGELOG.md` (one
  line: the B1 is read out, and what a readout does to the light).

**Proofs**, on a test machine through `remote_tree.py`, each fetched before
removed:

```sh
tools/repo/remote_tree.py HOST send b1
tools/repo/remote_tree.py HOST run b1 --detach -- .venv/bin/python -I tools/repo/emulator_check.py sonoff-b1
tools/repo/remote_tree.py HOST run b1 --detach -- .venv/bin/python -I tools/repo/emulator_check.py sonoff-pow
tools/repo/remote_tree.py HOST fetch b1 && tools/repo/remote_tree.py HOST remove b1
```

- `sonoff-b1`: exit status 0, every line PASS: `sonoff>readout`; `sonoff>readout,
  its light`; `sonoff>tasmota`; `sonoff>tasmota, its light`; `tasmota>sonoff`;
  `tasmota>sonoff, its light`; and the same three pairs for ESPHome. About 20
  minutes, two emulators (the prototype's, without the light step, took 15).
- `sonoff-pow`: the other kind on the record, once (40 minutes).
- By hand, recorded in its research: the four trials of section 2 again on the
  landed code (`scripts/b1_fade.py`); switched off and power cycled on each of
  the three firmwares.

**Shown to fail**, each once, in a copy with one change, recorded in its
research:

| The change | What must fail | Seen already |
|---|---|---|
| `KEPT_AS_REPORTED` without `state` | `tasmota>sonoff` and `esphome>sonoff`: each run stops at R2, "on your Wi-Fi but not in eWeLink" | **yes, with the prototype** (below) |
| the kind's template with the data pin's code on GPIO5 | `sonoff>tasmota, its light`: GPIO12 never moved, GPIO5 did | no |
| `esphome.yaml` with `data_pin: GPIO13` (built in the copy) | `sonoff>esphome, its light`: GPIO12 never moved, GPIO13 did | no |
| `switch.py` sending `switch` to it | `sonoff>readout, its light`: no pin moved at any switch (2.6.0 answers a `switch` and does nothing: seen) | the firmware's part, yes |
| the kind without `sonoff_keeps="record"` | the readout stops at `other_form` after the read | on the POW |
| the kind on Tasmota's Sonoff Basic module | **not caught by the check** (the pins move all the same): the kinds' test fails, and by hand `Color` has eight digits, not ten | no |

The first, seen 29 December with the prototype kind on `main` and `relay.py`
as it is (`evidence/mutation-answers/`): `sonoff>readout`, `sonoff>esphome` and
`sonoff>tasmota` passed, and each way back stopped at R2 as section 2 quotes,
its Sonoff firmware written and online at the stub: `FAIL  esphome>sonoff: not
converted` after the check's four runs, and the Tasmota way's first three runs
the same before the check was ended by hand.

### Left out, and why

- **An MY9231 in the emulator**: section 4.
- **The light's colour carried across a conversion** (eWeLink's record has the
  five channels): nothing is carried for any light yet; question 5.
- **The bulb put back off after a readout that found it off**: question 6.
- **A relay asked to keep its `switch`**: question 2.
- **A made-up light record in the test copy** (`flash.RAN`): 2.6.0 writes its
  own at its first start and nothing reads the "65535" it reports until a
  colour is set; the POW needed its factors to report at all, the B1 needs
  nothing to switch.
- **Going back with no backup**: refused, as the POW (`back_from_backup_alone`).
- **A fault suite for the kind**: the S20's covers the route; the kind adds no
  write.
- **The B1 R2**: no source says what eWeLink calls it or what it reports.

## 8. Shared with the POW R3's plan: what lands one after the other

Both add a kind made from the S20's, so both edit the same lists. Whichever
lands second rebases and takes the other's line in each:

- `tools/autoflash/kinds.py` (`EVERY`, the module constants' line),
  `tests/autoflash/test_kinds.py` (the made-from table, the lists by product,
  `SonoffKeepsTests` if the POW R3 touches it);
- `devices/status.json`, `devices/listed.json`,
  `website/api/report-schema.json` (made again, never merged by hand),
  `devices/status/*.json`;
- `artifacts/firmware.json`, `artifacts/SHA256SUMS`, `artifacts/README.md`,
  `NOTICES.md`, `.gitignore`;
- `README.md`, `devices/README.md`, `website/public/llms.txt`, `CHANGELOG.md`,
  `docs/device-research.md`, `docs/espressif-research.md`, `docs/emulator.md`,
  `docs/adding-a-device.md`, `tools/espressif/emulator/esp8266/README.md`;
- the tests that list ESP8266 kinds by product
  (`test_readout_esp8266.py`, `test_readout.py`, `test_flash_readout.py`,
  `stub_cloud/test_firmware.py`, `test_stock.py`), `test_flash.py`,
  `test_check.py`, `test_board.py`, `test_esphome_shared.py`.

**This plan's alone** (the POW R3 should not need them): `tools/ewelink/relay.py`,
`stub_server.py`, `switch.py`, `pins.py`, `esp8266-emu.sh`, `check.py`'s light
step, `tools/beken/emulator/fault_suite.py`'s `check_way`,
`tools/repo/emulator_check.py`. If the POW R3 changes `check.py`,
`check_way` or `flash.py`, steps 1 and 2 here are best landed first, being
small and device-free.

## 9. Risks

- **A real B1's flash is not what the test copy is.** Turned down before
  anything is read, Sonoff's firmware chosen again, the map and chip in its
  report; then the kind's `layout` changes.
- **eWeLink does not pass the `state` on, or answers it itself.** Then a real
  B1 is taken for not answering, as today. A readout is not held up where the
  bulb's LAN port answers, and is made and kept before the question either
  way; a run back to Sonoff's firmware stops at R2 with that firmware written
  and running. No worse than now; the first real run's log shows which.
- **A bulb on a firmware other than 2.6.0** (an earlier one) may answer the
  `state` otherwise: none is public to try.
- **The first word of the light record** counts starts, if read rightly. A
  readout starts Sonoff's firmware once and a check's restarts are seconds
  apart; nothing in the emulator took it into pairing. What a real bulb counts
  as a quick power cycle is not known.
- **The light during a readout.** What the driver chips show while the ESP
  restarts and runs the installer, which drives neither pin, is not known: the
  emulator has no such chip, and their datasheet was not read.
- **The pin looks miss a single frame on a busy computer**: the retry is for
  that; a step that fails so says which switch and that no pin moved.
- **ESPHome writes the light's state at most once a minute into the sector
  that also holds the Sonoff identity.** An automation that changes the colour
  every minute writes that often (question 3). The L1's does the same.
- **Tasmota's reset after seven quick power cycles** takes the kept Sonoff
  identity with its settings; a bulb is switched at the wall. It is also the
  only way back to its own network without opening the bulb, so it is left on
  and said on the page.
- **`sonoff-b1` inherits `product_model_decides`**: a `B1` on another firmware
  model is not this kind's and is sent nothing. Right for now.

## 10. Not proven

- A real B1: its flash chip, size map, boot.bin and settings record.
- That eWeLink passes an app's `state` to a B1 and its answer back (seen of a
  switch on another device; the stub does).
- What any frame says: the channels' order on the pins (Sonoff's is read from
  its record, Tasmota's and ESPHome's from their code), that data and clock
  are the right way round, a fade's steps, any level of light.
- That keeping `state` shows nothing on a real bulb: told from the data pin's
  share of looks, with every channel full; other colours not tried.
- What the bulb shows while the installer runs, and as each firmware starts.
- Bytes 4 to 7 of the light record, and what its first word counts.
- Whether Sonoff's 2.6.0 takes `type` and `zyx_mode` for more than the app's
  own display (it answered them; nothing was looked for).
- An earlier Sonoff version, and whether any B1 still runs one.
- The B1 R2: what eWeLink calls it and reports for it.

## 11. Questions for the maintainer, each with a recommendation

1. **The general answer: a list of settings kept as reported, `sledOnline`
   then `state`?** *Recommended: yes, as section 2. It is the question the
   tool already asks, extended by one name, and changes nothing for any
   device found answering today.* Default if unanswered: so.
2. **A relay's `switch` in that list too**, for a relay device that reports no
   LED setting and no readings? *Recommended: no. No kind needs it, and the
   race switches a load. Add it the day a device shows the need.* Default: no.
3. **A light's state written to flash at most once a minute (the shared
   base's, as the L1), or less often?** The sector also holds the Sonoff
   identity; a bulb is power cut by design, so what is not yet written is
   lost at the wall. *Recommended: as the L1, 60 s, said on both pages; an
   issue to measure what a colour changed each minute costs the sector, for
   both lights.* Default: 60 s.
4. **An issue for LED driver chips and meters inside the ESP8266 emulator**,
   one image for the B1's MY9231 and the POWs' meters? *Recommended: open it,
   P3, not started under this one.* Default: opened by the session that lands
   this.
5. **The light's colour carried across a conversion?** After one, Tasmota
   starts at a dim white and ESPHome at both whites full. *Recommended: not
   for Readout wanted; an issue for it before the B1 wants testers, with the
   L1's.* Default: so.
6. **A bulb that was off before a readout put back off after it?** Sonoff's
   firmware comes on at every start. *Recommended: no code; the page and the
   changelog line say it. The tool otherwise sends a device nothing it did not
   ask for.* Default: so.
7. **`PowerOnState 1` and `RESTORE_AND_ON`: on as the power returns**, as
   Sonoff's firmware, against Tasmota's and the L1's "as it was"?
   *Recommended: yes. A bulb left off in an app would otherwise stay dark at
   its wall switch.* Default: yes.
8. **The template without Tasmota's pad button on GPIO0?** *Recommended:
   without: nothing is on the pad, and the check presses what a template
   calls a button.* Default: without.

# Sonoff 4CH Pro R2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-4chpror2.json)](README.md)

## Where it stops

The device eWeLink calls `4CHPROR2` reports Sonoff's firmware `PSF-B04-GL`,
some 3.4.1 and some 3.8.2 (first stages sent in), the name the
[Dual R2's](../sonoff-dualr2/README.md) build of that firmware calls itself,
and eWeLink offers it the same 3.8.2 as every device on `PSF-B04-GL` seen.
The tool takes it the S20's way, as it takes the Dual R2: its routes to
Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted or read out.

**Its pins are Blakadder's template for the "Sonoff 4CH Pro (R2)"**, and
ESPHome's page for the 4CH Pro R2 gives the same
([more](#the-device)). No source shows the board of a device eWeLink calls
`4CHPROR2`: that it is the 4CH Pro R2 they describe rests on its name. A
readout leaves the device on Sonoff's firmware, so the pins matter only once
it is converted.

**Its ESP8285 drives no relay and reads no button.** A second chip, an
STM32, does both, as sources describe the board: it drives the relays from
the ESP8285's lines, and presses the ESP8285's button lines for the case's
buttons, a 433 MHz remote and the modes set by switches on the board
([more](#its-second-chip-and-its-switches)). Tasmota is given its own Sonoff
4CH Pro module for that, as Blakadder's template has it. How either firmware
gets on with the interlock and inching modes on a real one is not shown
here ([open](research.md#questions-still-open)). Relays of a 4CH Pro have been
reported to switch by themselves: read
[what to keep off them](#relays-that-switch-by-themselves) first.

**Interlock or inching set in the eWeLink app, not by the board's switches,
goes with it to Tasmota** ([how](../../docs/what-happens.md#interlock)), **not to
ESPHome**: there two relays can be on together, and a relay stays on until it is
switched off, unless you set both again
([how](../../docs/what-happens.md#interlock-on-esphome)). If you set either in the app, take off a motor, or anything else that
is unsafe without it, before you convert the device, to either: nothing keeps
the relays apart until the tool has set Tasmota up, or you ESPHome. How the two get on with the
board's second chip is not shown.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not a 4CHPROR2's own flash: the 3.8.2 eWeLink offers it,
on an S26R2's flash that FlashDumps publishes (its boot.bin, its stores,
its radio calibration), with its account at the stub naming its product
`4CHPROR2`; and again with the 3.4.1 of that build that FlashDumps publishes
as the 4CH Pro's, in its place. So what it shows is that the tool takes a
device eWeLink calls a 4CHPROR2 as this one, and reads it out and leaves it
on Sonoff's firmware as it does the S20, from both versions 4CHPROR2s
report. No 4CHPROR2's whole flash is published: a real one's readout is the
first on its boot.bin and its flash chip. The emulator does not show the
device's hardware: its second chip, its buttons, its relays, its LED, its
radio or its switches.

## The device

Sonoff's four-channel Wi-Fi switch, with a 433 MHz receiver for Sonoff's
remotes, on an ESP8285, an ESP8266 with its 1 MB flash inside the chip, its
Sonoff firmware started by Sonoff's boot.bin rather than a partition table,
as the S20's ([how its update works](../../docs/espressif-research.md#the-update-path)).
Its [user guide](https://wiki.kewl.org/_media/tools:4ch_pro.pdf) says it
takes 90 to 250 V AC or 5 to 24 V DC, and that its relays give no voltage of
their own: each can switch a circuit of its own.

| | |
|---|---|
| Chip | ESP8285, as Tasmota's page for the 4CH Pro names it; an STM32F030C6 reads the buttons, switches and radio and drives the relays ([below](#its-second-chip-and-its-switches)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B04-GL`, the [Dual R2's](../sonoff-dualr2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `4CHPROR2`, says a device is a 4CH Pro R2 |
| Product models | `4CHPROR2` |
| Relay lines | GPIO12 (relay 1), GPIO5 (relay 2), GPIO4 (relay 3) and GPIO15 (relay 4), to the second chip |
| Status LED | GPIO13, inverted |
| Button lines | GPIO0, GPIO9, GPIO10 and GPIO14, buttons 1 to 4, from the second chip |

Pins from Blakadder's
[Sonoff 4CH Pro (R2) template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_4CH_Pro)
(at 30d9c9b1), which
[Tasmota 16.0.0's TEMPLATES.md](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
carries too, on Tasmota's own Sonoff 4CH Pro module (`"BASE":23`): buttons 1
to 4 GPIO0, GPIO9, GPIO10 and GPIO14, relays 1 to 4 GPIO12, GPIO5, GPIO4 and
GPIO15, LED GPIO13 inverted, GPIO1 to GPIO3 free. The Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) is that template whole, under
the name the tool gives it; the kinds' test holds it to Tasmota's.
[ESPHome's page for the 4CH Pro R2](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-4CH-Pro-R2/index.md)
(at a0dbbccd) gives the same buttons, relays and LED. It also says that
using the status LED "may cause relay 4 to activate on power up", which this
project's ESPHome uses: whether a real one does so is not known.

The pins are in keeping with the firmware it reports, one four-channel build
for every device on `PSF-B04-GL`, which switches GPIO12, 5, 4 and 15 from
GPIO0, 9, 10 and 14, read from the firmware and seen in the emulator
([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)).

If a `4CHPROR2` is another board than the one these describe, Tasmota or
ESPHome would start on it with a relay or button on the wrong pin; its
Sonoff firmware, and a readout, are not affected.

## Its second chip and its switches

The board has switches for how its relays work, which the
[4CH Pro R3](../sonoff-4chpror3/README.md) has in the eWeLink app instead.
As its user guide has them:

| Switch | Set to | What it does |
|---|---|---|
| S6 | 0 | Interlock: one relay on at a time, whatever K5 is |
| S6 | 1 | Each channel as K5 sets it |
| K5, one for each channel | 1 | Self-locking: a press switches the relay on or off |
| K5, one for each channel | 0 | Inching: the relay comes on, then goes off by itself |
| K6 | 0000 to 1111 | How long inching lasts, 16 seconds to 1 second |

The guide says to unplug the device before you change one: a change made with
the power on does nothing, and is dangerous.

The STM32 reads those switches, not the ESP8285, and keeps the firmware there
in step by pressing its button lines: in interlock, say, once more for the
relay that goes off (inferred from what Tasmota's author says of the first
4CH Pro). For normal use on Tasmota,
[Tasmota's page](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-4CH-Pro.md)
recommends S6 at 1, K5 all at 1 and K6 all at 0. It says interlock and
inching work with Tasmota too; Tasmota's author built the module for them on
the first 4CH Pro, and one owner of that wrote "hard inching works
flawlessly (K5/1-4 all on)", though K5 at 1 is self-locking by the guide, so
which mode they ran is unclear ([research](research.md#its-second-chip)).

### Relays that switch by themselves

Owners of the 4CH Pro R2, and of 4CH Pros of no stated revision, have
reported relays switching on and off with nobody pressing anything
([Tasmota #2192](https://github.com/arendst/Tasmota/issues/2192)), and
Tasmota's page warns that radio interference can press the 4CH Pro's buttons
at random. The STM32 reads the radio and presses the button lines for it, so
Tasmota sees a button's press.

**Do not connect a motor, a heater or anything else that is unsafe if it
starts or stops with nobody there.**

If a relay does switch by itself, clear the learnt remotes: hold S5 until the
four LEDs light up green and go off (the user guide). It may not last, or not
help: it stopped it on one R2 for about a year, then it started again, and it
did not cure another owner's 4CH Pro
([research](research.md#its-second-chip)).

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins on Tasmota's Sonoff 4CH Pro module (`tasmota_base`), written as on
  the [S20](../sonoff-s20/README.md#files). Each button switches its own
  relay as it is pressed, and again as it is let go after a second or more,
  as that module has it.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), four button lines, each
  switching its own relay as it is pressed, and four relays, built on
  Arduino's core into one image, eboot then the app, which the installer
  writes raw as on the S20. Its flash mode is DOUT, as Sonoff's own boot.bin
  on a `PSF-B04-GL` device's dump is set. What it reports, and where it sits
  in the flash, in [`esphome.md`](esphome.md).
- **Flash layout**: Sonoff's 1 MB one under boot.bin, two app slots of
  512 KB, as the S20's; the tool reads where each part is from the device
  (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
- **Calibration**: none, as it has no meter.
- **Back to Sonoff** (`--firmware sonoff` on a device the tool converted):
  the installer writes back the backup the tool took first, the device's
  whole flash; with no backup, Sonoff's firmware as eWeLink offers it, with
  the identity the device keeps, as on the S20
  ([`routes/esp8266/sonoff.py`](../../tools/autoflash/routes/esp8266/sonoff.py)).
- **How it is converted**: through this tool's installer, on the ESP8266's
  own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).

# Sonoff Basic

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-basic.json)](README.md)

## Where it stops

The device eWeLink calls `BASIC`, with Sonoff's firmware `ITA-GZ1-GL`, taken
to be the first Sonoff Basic ([why](research.md#which-basic-it-is)). eWeLink
offers it 3.8.1 of the [S20's](../sonoff-s20/README.md) build, the same program
as the S20's 3.8.2 but for its version
([compared](research.md#its-sonoff-firmware)). The tool takes it the S20's way:
its routes to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, and of real ones only
first stages have been sent in.

**Its pins are Itead's own**, from the schematic it published for the Sonoff,
as the first Basic was called, and Blakadder's template for the Sonoff Basic
gives the same ([more](#the-device)). None was checked on a real one by this
project.

**A readout is wanted**, and leaves the device on Sonoff's firmware
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the whole flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a test
copy that is not a Basic's own flash: the 3.8.1 eWeLink offers a `BASIC`, on an
S26R2's flash (its boot.bin, its stores, its radio calibration), with its
account at the stub naming its product `BASIC` and its firmware `ITA-GZ1-GL`.
There it also went to Tasmota and to ESPHome and back from each, its button
switching its relay on each. The emulator does not show the device's hardware:
its button, its relay or its LED.

**If yours is on a version before 3.8.1**, what happens depends on which:

- **Before 3.4.0**, as the 1.6.0 some report: update it in the eWeLink app
  first, to the 3.8.1 eWeLink offers it. The tool says so and sends it nothing,
  as such a version keeps your Wi-Fi and the device's identity where the tool
  does not read them
  ([more](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)). A
  Sonoff Basic's public flash on 1.6.0, run in the emulator as an S20, stayed
  paired through the update, to the S20's 3.8.2, and was then read out whole
  ([how](research.md#a-public-flash)).
- **3.4.0 or 3.5.0**, as others report: the tool reads it out as it is, but less
  was shown. Neither was found published for this build, so neither was run.
  What was run is 3.4.1 of another Sonoff build, the Dual R2's, on a device
  calling itself `ITA-GZ1-GL`: it took the installer and came back as 3.8.1 did.
  You can update yours to 3.8.1 first too, the version this was shown on.

**A `BASIC` on another firmware is sent nothing.** eWeLink has given that name
to devices on two other firmware models
([which](research.md#which-basic-it-is)). The tool counts one as a device it has
not seen: its readout is what eWeLink says of it and the firmware eWeLink offers
it.

## The device

The first Sonoff Basic, an inline Wi-Fi switch with one relay and no meter,
[90 to 250 V AC and at most 10 A, 2200 W](https://web.archive.org/web/20170704235028/https://www.itead.cc/wiki/Sonoff)
by Itead's page for it: put no more than that on it, less if its label says
less. It is not the [BASICR2](../sonoff-basicr2/README.md), the
[BASIC2](../sonoff-basic2/README.md), the
[BASICR4](../sonoff-basicr4/README.md) or the
[Basic Gen5](../sonoff-basic-1gs/README.md), each a device of its own. Its
Sonoff firmware is started by Sonoff's boot.bin rather than a partition table,
as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266, by [Itead's schematic](https://web.archive.org/web/20190219230438/https://www.itead.cc/wiki/images/f/ff/Sonoff-Schematic.pdf) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, a 25Q80 on the schematic |
| Stock model | `ITA-GZ1-GL`, which other devices' firmware reports too ([which](research.md#which-basic-it-is)): only eWeLink's product model, `BASIC` in [the first stages sent in](../../docs/espressif-research.md#the-first-basics-firmware), says a device is a Basic |
| Product models | `BASIC` |
| Relay | GPIO12, a red light in its LED with it |
| Status LED | GPIO13, inverted |
| Button | GPIO0 |
| Free pin | GPIO14, the fifth pin of the serial header |

Pins from that schematic.
[Blakadder's template for the Sonoff Basic](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_basic)
gives the same, which Tasmota's own list of templates carries too
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md))
and which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows.
[ESPHome's page for a light switch made of one](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-Basic-DIY-light/index.md)
has the same relay and LED.

**A switch of your own on GPIO14** does nothing on Tasmota or ESPHome until
you say it is there: on Tasmota, choose it for GPIO14 on its web page; on
ESPHome, add it to the config ([how](esphome.md#a-switch-on-gpio14)).

**The mains runs on the same board as that header**: never open the case, or
connect anything to it, with the mains on.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on - is carried across **from Sonoff's firmware to Tasmota**, and the end of
the run says so. After a power cut Sonoff's firmware leaves such a relay off; on
Tasmota one that was on comes back on, for its whole time again.
**It is not carried to this project's ESPHome**: there the relay stays on until it is
switched off, unless you set `Relay inching`. [What happens to your
device](../../docs/what-happens.md#inching) says how to change it on each, and what
the run says of a time it cannot carry.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins, written as on the [S20](../sonoff-s20/README.md#files).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the S20's config under this
  device's name, its pins the same, built on Arduino's core into one image,
  eboot then the app, which the installer writes raw as on the S20. What it
  reports, and where it sits in the flash, in [`esphome.md`](esphome.md).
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

# Sonoff TX 2-gang

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-tx2c.json)](README.md)

## Where it stops

The device eWeLink calls `TX2C` reports Sonoff's firmware `PSF-B04-GL`
3.8.0, the name the [Dual R2's](../sonoff-dualr2/README.md) build of that
firmware calls itself, whose 3.8.2 eWeLink offers the devices on
`PSF-B04-GL`. The tool takes it the S20's way, as it takes the Dual R2: its
routes to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, and of a real one only
a first stage has been sent in.

**Its pins are Blakadder's for the TX two-gang.** No source names the
product model `TX2C` with a board: that it is the TX series two-gang those
templates describe is read from its name ([more](#the-device)). Sonoff's
T1 and TX wall switches have come in more than one board, and the FCC
filings of two TX models record changes granted in December 2021 (on the
T0US, part of the LED circuit removed and a connector's pins rewired; on
the T2T3US, a chip replaced outside the radio), as the grants' notes say;
what those did to the pins, no source seen says. A readout leaves it on Sonoff's firmware, so the pins matter only
once it is converted; a real one's readout, or a photo of its board, is
what would settle them.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not a TX2C's own flash: the Dual R2's build of 3.8.2, on
an S26R2's flash that FlashDumps publishes (its boot.bin, its stores, its
radio calibration), with its account at the stub naming its product
`TX2C`. So what it shows is that the tool takes a device eWeLink calls a
TX2C as this one, and reads it out and leaves it on Sonoff's firmware as it
does the S20, from 3.8.2; and again with a 3.5.1 of that build, a two-gang
wall switch's that FlashDumps publishes, in its place. No app of the 3.8.0
a TX2C reports is published, so none was run. No TX2C's whole flash is
published either: a real one's readout is the first on its boot.bin, its
flash chip and the app it runs. The emulator does not show the device's
hardware: its touch panels, its relays or its LED.

## The device

Sonoff's TX series wall switch with two gangs, a touch panel for each in
place of a button, on an ESP8285, an ESP8266 with its 1 MB flash inside the
chip, its Sonoff firmware started by Sonoff's boot.bin rather than a
partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).
Sonoff sells the two-gang as the T0, T1, T2 and T3 (`T0EU2C` and the
like), the T1, T2 and T3 taking 433 MHz remotes too; Tasmota's page for the
TX series says their boards are the same, but for the T0's having no radio
([`Sonoff-TX-Series.md`](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-TX-Series.md)).
[SonoffLAN's device list](https://github.com/AlexxIT/SonoffLAN/blob/5f376c25c89fcd7cd198d2e4b6fb5bb4a24a2a6c/DEVICES.md)
gives eWeLink's `TX2C` two channels, beside `TX1C` with one and `TX3C`
with three, on firmware 3.8.0. Which of the T0 to T3 a device eWeLink
calls `TX2C` is, no source seen says.

| | |
|---|---|
| Chip | ESP8285, as Tasmota's Sonoff T1 2CH module names it (`tasmota_template.h` in [Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B04-GL`, the [Dual R2's](../sonoff-dualr2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `TX2C` in [the first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name), says a device is a TX 2-gang |
| Product models | `TX2C` |
| Relays | GPIO12 (relay 1) and GPIO5 (relay 2) |
| Status LED | GPIO13, inverted |
| Buttons | GPIO0, touch panel 1, and GPIO9, touch panel 2 |

Pins from Blakadder's templates for the TX two-gang, each the same:
[T0](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T0EU2C),
[T1](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T1EU2C),
[T2](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T2EU2C)
and [T3](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T3EU2C)
(models `T0EU2C` to `T3EU2C`, on Tasmota's Sonoff T1 2CH module; their
pages name no board revision): touch panel 1 GPIO0, touch panel 2 GPIO9,
relay 1 GPIO12, relay 2 GPIO5, LED GPIO13 inverted, GPIO1 to GPIO3 free,
which the Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py)
follows. Tasmota's own list of templates carries the same four
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
and the [T2 UK two-gang's](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T2UK2C)
the same but its LED, given as a dimmable output. Tasmota's own Sonoff T1
2CH module (`tasmota_template.h` in
[Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h))
has the same, and ESPHome's pages for the earlier T1 touch switches, its
[R1](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-T2-T3/index.md)
and [R2](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-R2/index.md),
give the two-gang the same touch panels, relays and status LED. No source
seen gives the 433 MHz receiver a pin on the ESP8285.

The pins are in keeping with the firmware it reports. The Dual R2's build
is one four-channel build for every device on `PSF-B04-GL`, which switches
GPIO12 from GPIO0 and GPIO5 from GPIO9, read from the firmware and seen in
the emulator ([the Dual R2's build](../../docs/espressif-research.md#the-dual-r2s-build)):
on this board those are touch panel 1 and relay 1, and touch panel 2 and
relay 2.

None of these names the product model `TX2C`, nor a revision of the TX
two-gang: that a device eWeLink calls `TX2C` is the TX two-gang they
describe is read from its name. The FCC filings for the T0's US model
(`2APN5T0US`) and for the T2 and T3's (`2APN5T2T3US`), first granted in
December 2018, each had a change granted in December 2021: for the T0US,
part of the LED indicator's circuit taken out and a connector's (J2) pins
wired in another order; for the T2T3US, a chip replaced outside the radio,
as the grants' notes on fccid.io say. Their internal photos were not read
([research](research.md#what-it-is)). If a `TX2C` is another board, Tasmota
or ESPHome would start on it with a relay or touch panel on the wrong pin;
its Sonoff firmware, and a readout, are not affected.

The LED on GPIO13 does something different on each firmware, as on the
[TX 1-gang](../sonoff-tx1c/README.md#the-device): Sonoff's firmware makes it
the Wi-Fi LED, ESPHome its status LED, and Tasmota lights it while a relay
is on, the tool's template being on Tasmota's Sonoff Basic module (the
kind's `tasmota_base`), where for Blakadder's templates, on the T1 2CH module, it lights
it while both are off
([`support_tasmota.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_tasmota.ino#L1370-L1376)).

### Interlock and inching

If you set interlock (only one gang on at a time) or inching (a gang that
switches off by itself after a time) in the eWeLink app, it goes with the switch
**to Tasmota**, and the end of the run says so
([how](../../docs/what-happens.md#interlock)). **It is not carried to this project's
ESPHome**, unless you set it there again
([how](../../docs/what-happens.md#interlock-on-esphome)):
both gangs can be on together, and a gang stays on until it is switched off.
Sonoff's firmware for the TX 2-gang has both settings
([what was seen](../../docs/espressif-research.md#its-interlock-and-inching));
whether the app offers them for it is not known. Take off anything that is unsafe
without them before you convert the switch, to either: nothing keeps the gangs
apart until the tool has set Tasmota up, or you ESPHome.

### Touches nobody made

**Do not connect a motor, a heater or anything else that is unsafe if it starts
or stops with nobody there.** On Tasmota, relays of the earlier T1 wall
switches, two-gangs among them, have switched with nobody near, their owners
reported ([Tasmota #5449](https://github.com/arendst/Tasmota/issues/5449), 2019
to 2022), and so have some three-gangs' on Sonoff's own firmware. Tasmota's
author closed it as a hardware matter. Of the TX two-gang, that issue has two
owners of a `T2EU2C`: one had such touches on Tasmota but not on Sonoff's
firmware, the other none on one newly fitted. Several owners said they ended
with Tasmota 8.1; the owner of a T3 EU had them on 9.3.1. No source seen says
whether they happen on the Tasmota the tool installs, or on this project's
ESPHome.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins, written as on the [S20](../sonoff-s20/README.md#files). Touch panel
  1 switches relay 1, and touch panel 2 relay 2.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the
  [Dual R2's](../sonoff-dualr2/README.md#files) config under this device's
  name without its case button, its buttons on GPIO0 and GPIO9 the touch
  panels, built on Arduino's core into one image, eboot then the app, which
  the installer writes raw as on the S20. Its flash mode is DOUT, as Sonoff's own boot.bin on a
  `PSF-B04-GL` device's dump is set. What it reports, and where it sits in
  the flash, in [`esphome.md`](esphome.md).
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

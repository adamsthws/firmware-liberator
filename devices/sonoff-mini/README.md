# Sonoff MINI

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-mini.json)](README.md)

## Where it stops

The device eWeLink calls `MINI` reports Sonoff's firmware `PSF-BD1-GL`, a
build of its own (`FWSW-01DIY85`), of which eWeLink offers it 3.8.1. The tool
takes it the S20's way: its routes to Tasmota and to ESPHome, and back to
Sonoff's firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops),
with this device's own template and ESPHome. No real one has been converted,
and of real ones only first stages have been sent in.

**Its pins are Blakadder's for the Sonoff Mini**, and ESPHome's page for it
and a labelled photo of its board give the same ([more](#the-device)). None
was checked on a real one by this project.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not a MINI's own flash, as none is published: the 3.8.1
eWeLink offers a MINI, on a Mini R2's flash that FlashDumps publishes, whose
firmware is the same build and names the same model, with its account at the
stub naming its product `MINI`; and again on that flash's own 3.6.0. So what
it shows is that the tool takes a device eWeLink calls a MINI as this one, and
reads it out and leaves it on Sonoff's firmware as it does the S20. Of the
other versions real ones report, 3.3.0, 3.7.6 and 3.8.0, no app is published,
so none was run, and one on 3.3.0 is to be updated in the eWeLink app first: the
tool sends nothing to a device on a version before 3.4.0, as it cannot tell where
that keeps the Wi-Fi and the identity
([why](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)). There it also went to Tasmota and to ESPHome and back from
each, its button and its wall switch each switching its relay. The emulator
does not show the device's hardware: its button, its relay or its LED.

**In DIY mode the tool cannot reach it.** The tool goes through eWeLink, and
a MINI in Sonoff's DIY mode is not connected to it. Put it back in eWeLink
mode and pair it with the eWeLink app first
([more](research.md#diy-mode)).

## The device

A small in-wall Wi-Fi switch, rated 10 A, with terminals S1 and S2 for a wall
switch, and an antenna wire outside its case. Not the MINIR2, which followed
it, nor the [MINI Extreme](../sonoff-minir4/README.md) (`MINIR4`), an ESP32.
Its Sonoff firmware is started by Sonoff's boot.bin rather than a partition
table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8285, by one of the two configs on ESPHome's page ([sources](research.md#what-it-is)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip if that is an ESP8285 |
| Stock model | `PSF-BD1-GL`, which a Mini R2's published flash names too: only eWeLink's product model, `MINI` in [the first stages sent in](../../docs/espressif-research.md#the-minis-build), says a device is a MINI |
| Product models | `MINI` |
| Relay | GPIO12, a red LED with it |
| Status LED | GPIO13, blue, inverted |
| Button | GPIO0 |
| Wall switch | GPIO4, the terminal S2; S1 is ground |
| DIY jumper | GPIO16, on two header pins marked OTA |
| Meter | none: no source gives it one |

Pins from [Blakadder's template for the Sonoff Mini](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_mini)
(on Tasmota's Sonoff Basic module), which Tasmota's own list of templates
carries too
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
and which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows. The same pins are on
[ESPHome's page for the Sonoff Mini Relay](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-Mini-Relay/index.md)
and written on
[a photo of its board](https://user-images.githubusercontent.com/3912017/66733148-dfc3d300-ee5e-11e9-8715-87c8ecb844a7.jpg),
marked `MINI V1.2`, which Tasmota's page for it shows.

**Its wall switch** switches the relay over each time it changes, turned on
or off, on Tasmota and on ESPHome alike, as on the
[MINI Extreme](../sonoff-minir4/README.md), and as Sonoff's firmware does
unless set otherwise in eWeLink ([more](research.md#its-wall-switch)): a
rocker, or a pair of two-way switches, that worked so goes on working. A
switch mode set in eWeLink, if yours offers one, is not carried across a
conversion: set it again afterwards, on Tasmota with `SwitchMode1` in its
console, on ESPHome in its config. If yours is a push button, Tasmota and
ESPHome switch the relay twice for each push, as you press it and as you let
it go, until you do: on Tasmota, give `SwitchMode1 3`; on ESPHome, see
[`esphome.md`](esphome.md#what-it-reports).

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on - is carried across **from Sonoff's firmware to Tasmota**, and the end of
the run says so. After a power cut the relay's whole time starts again, as on
Sonoff's firmware.
**It is not carried to this project's ESPHome**: there the relay stays on until it is
switched off, unless you set `Relay inching`. [What happens to your
device](../../docs/what-happens.md#inching) says how to change it on each, and what
the run says of a time it cannot carry.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Blakadder's
  pins, written as on the [S20](../sonoff-s20/README.md#files).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the S20's config under this
  device's name, with its wall switch, built on Arduino's core into one
  image, eboot then the app, which the installer writes raw as on the S20.
  Its flash mode is DOUT, as Sonoff's own boot.bin on a Mini R2 is set. What
  it reports, and where it sits in the flash, in [`esphome.md`](esphome.md).
- **Flash layout**: Sonoff's 1 MB one under boot.bin, two app slots of
  512 KB, as the S20's; the tool reads where each part is from the device
  (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
- **Calibration**: none, as no source gives it a meter.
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

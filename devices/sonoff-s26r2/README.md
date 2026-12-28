# Sonoff S26R2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-s26r2.json)](README.md)

## Where it stops

The S26R2 runs another build of the S20's Sonoff firmware, the same version
under another model name, and the tool takes it the S20's way: its routes to
Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, nor read out.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on an
S26R2's own flash, the one FlashDumps publishes (its boot.bin, its stores,
its radio calibration), with its own Sonoff firmware, 3.8.2, as FlashDumps
publishes it: the dump itself was on 3.5.1, waiting to be paired. Its
account at the stub names its product `S26R2`. The emulator does not have
the S26R2's flash chip, so what it shows is the tool's way through the
device's own firmware and layout, not its hardware.

## The device

Sonoff's smart plug on an ESP8285, an ESP8266 with its flash inside the
chip, its Sonoff firmware started by Sonoff's boot.bin rather than a
partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).
The original S26 and the S26R1 report another firmware model, the S20's, and
are on [their own page](../sonoff-s26/README.md).

| | |
|---|---|
| Chip | ESP8285 ([Blakadder's template page](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_S26R2)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip, as Blakadder's page says and an S26R2's public dump is |
| Stock model | `PSF-B01-GL`, which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `S26R2` in [readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name), says a device is an S26R2 |
| Product models | `S26R2` |
| Relay | GPIO12 |
| Status LED | GPIO13, inverted |
| Button | GPIO0 |

Pins from [Blakadder's template for the Sonoff S26 R2](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_S26R2)
(model `S26R2`, on Tasmota's Sonoff S2X module, the S20's): button GPIO0,
relay GPIO12, LED GPIO13 inverted, GPIO1 to GPIO3 free, which the Tasmota
template in [`kinds.py`](../../tools/autoflash/kinds.py) follows. Tasmota's
page for the S26 has a section on the
["S26 Release 2"](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-S26-Smart-Socket.md),
on where to connect to it, with no pins of its own.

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
  device's name, built on Arduino's core into one image, eboot then the
  app, which the installer writes raw as on the S20. Its flash mode is DOUT,
  as Sonoff's own boot.bin on an S26R2 is set. What it reports, and where it
  sits in the flash, in [`esphome.md`](esphome.md).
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

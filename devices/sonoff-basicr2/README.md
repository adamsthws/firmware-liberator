# Sonoff BASICR2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-basicr2.json)](README.md)

## Where it stops

The BASICR2 runs the [S26R2's](../sonoff-s26r2/README.md) build of
Sonoff's firmware, the S20's version under another model name, and the tool
takes it the S20's way: its routes to Tasmota and to ESPHome, and back to
Sonoff's firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops),
with this device's own template and ESPHome. No real one has been
converted, nor read out.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
real BASICR2's flash that someone published (its boot.bin, its stores, its
radio calibration), its identity made up, with Sonoff's 3.8.2 for its
firmware model written into it, as FlashDumps publishes it. Its account at
the stub names its product `BASICR2`. It was shown again on the earlier
versions real ones are seen on: on that flash's own 3.7.6, and on 3.5.1
from the S26R2's public flash, each offered that 3.8.2 as eWeLink offers
it, the readout and both conversions went the same way. The
emulator does not show the device's hardware: its relay, its LED, or its
flash chip, which the emulator answers for as another make's.

## The device

An inline Wi-Fi switch with one relay and no 433 MHz receiver
([its user manual](https://cdn.shopify.com/s/files/1/0252/6615/9704/files/BASIC-R2_User_Manual.pdf)), on an
ESP8285, an ESP8266 with its 1 MB flash inside the chip, its Sonoff firmware
started by Sonoff's boot.bin rather than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8285 ([the PSF-B01 module's datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf); [ESPHome's page](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-BASIC-R2-v1.4/index.md) builds for its `esp8285` board) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip, as a BASICR2's public dump is ([research](research.md#its-flash)) |
| Stock model | `PSF-B01-GL`, the [S26R2's](../sonoff-s26r2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `BASICR2`, says a device is a BASICR2 |
| Product models | `BASICR2` |
| Relay | GPIO12, which lights the red side of its LED too |
| Status LED | GPIO13, inverted |
| Button | GPIO0, on the board's `KEY` pad too |

Pins from [Blakadder's template for the Sonoff BASICR2](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_BASICR2)
(model `BASICR2`, on Tasmota's Sonoff Basic module): button GPIO0, relay
GPIO12, LED GPIO13 inverted, GPIO1 to GPIO3 free, the S20's, which the
Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py) follows.
Tasmota's own Sonoff Basic module (`tasmota_template.h` in
[Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h))
has the same button, relay and LED. Blakadder's page says the BASICR2 has
no contact for GPIO14, and a pad for GPIO2 (`IO2`) instead, which must not
be held low as the device starts. [ESPHome's page for the BASICR2 v1.4](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-BASIC-R2-v1.4/index.md)
gives the same button, relay and LED, the LED blue where earlier boards'
is green.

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
  as Sonoff's own boot.bin on a BASICR2 is set. What it reports, and where
  it sits in the flash, in [`esphome.md`](esphome.md).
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

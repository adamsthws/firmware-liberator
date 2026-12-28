# Sonoff SV

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-sv.json)](README.md)

## Where it stops

The SV runs the S20's Sonoff firmware, the same model and version, so the
tool takes it the S20's way: its routes to Tasmota and to ESPHome, and back
to Sonoff's firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops),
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
test copy that is not an SV's own flash: Sonoff's 3.8.2 as published for
the S26R1 and the SV, which is byte for byte the S20's, on an S26R2's flash
(its boot.bin, its stores, its radio calibration), with its account at the
stub naming its product `SV`. So what it shows is that the tool takes a
device eWeLink calls an SV as this one, and reads it out and leaves it on
Sonoff's firmware as it does the S20. No SV's flash has been read: a real
one's readout is the first on its boot.bin and flash chip.

## The device

A relay board for 5 to 24 V DC that
[Tasmota's page](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-SV.md)
describes as almost the same as the Basic R1, with three more pins on headers, on an ESP8266, its
Sonoff firmware started by Sonoff's boot.bin rather than a partition table,
as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266 |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, a 25Q80DVSIG ([ESPHome's page](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-SV/index.md)) |
| Stock model | `PSA-B01-GL`, the [S20's](../sonoff-s20/README.md) and the [S26's](../sonoff-s26/README.md) too: only eWeLink's product model, `SV` in [readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name), says a device is an SV |
| Product models | `SV` |
| Relay | GPIO12, with the red LED |
| Status LED | GPIO13, inverted |
| Button | GPIO0 |
| Free pins | GPIO4, GPIO5 and GPIO14 on headers, and the ADC |

Pins from Tasmota's own Sonoff SV module (`tasmota_template.h` in
[Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h)),
which the Tasmota template in [`kinds.py`](../../tools/autoflash/kinds.py)
follows, its free pins left for you to set; the pins on
[ESPHome's page for the SV](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-SV/index.md)
agree. ESPHome's page sets its status LED not inverted, where Tasmota's
module has it inverted; this project's ESPHome follows Tasmota's.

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
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own
  Sonoff SV module's pins, its base Sonoff Basic, as on the
  [S20](../sonoff-s20/README.md#files).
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

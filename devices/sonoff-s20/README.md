# Sonoff S20

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-s20.json)](README.md)

## Where it stops

The tool's route for it is half built. In the ESP8266 emulator, on the S20's
own Sonoff 3.8.2, it sends the installer through eWeLink, Sonoff's own
updater installs it, the installer backs up the whole flash, and it moves to
the link the firmware is written from where boot.bin is one known to start
it there ([research](research.md#the-route-in-the-emulator)). Writing Tasmota
or ESPHome is not built yet. No real one has been converted.

## The device

Sonoff's smart plug on an ESP8266 with 1 MB of flash, its Sonoff firmware
started by Sonoff's boot.bin rather than a partition table
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266 |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB |
| Stock model | `PSA-B01-GL` |
| Relay | GPIO12 |
| Status LED | GPIO13, inverted |
| Button | GPIO0 |

Pins from Tasmota's own Sonoff S2X module, which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py), once its route
  is built.
- **ESPHome**: none yet.
- **Flash layout**: Sonoff's 1 MB one under boot.bin, two app slots of
  512 KB; the tool reads where each part is from the device and the
  installer's build (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
- **Calibration**: none, as it has no meter.
- **Back to Sonoff**: not built yet. The backup the tool takes first is the
  device's whole flash, which a serial connection can write back. There is
  no way back without it - a seal in the flash binds Sonoff's firmware to its
  chip - so nothing writes over Sonoff's firmware until it is kept, or you
  choose to go on without one (`--no-backup`, or the answer when it will not
  come). An unattended run whose backup failed stops there, Sonoff's firmware
  untouched.
- **How it is converted**: through this tool's installer, as the other
  devices are, on the ESP8266's own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).

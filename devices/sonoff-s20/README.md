# Sonoff S20

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-s20.json)](README.md)

## Where it stops

The tool's routes to Tasmota and to ESPHome, and the way back to Sonoff's
firmware from either, are built. In the ESP8266 emulator, on the S20's own Sonoff 3.8.2,
it sends the installer through eWeLink, Sonoff's own updater installs it,
the installer backs up the whole flash, moves to the link the firmware is
written from where boot.bin is one known to start it there, and writes
official Tasmota: the full build from there, or Tasmota lite, which then
updates itself to the full build, where boot.bin is one the tool does not
know; or this project's ESPHome from there. Where boot.bin is one the tool
does not know, ESPHome is written from Sonoff's second app slot instead, as
Tasmota lite is. Tasmota and ESPHome join
your Wi-Fi, and Tasmota is set up as on every device
([research](research.md#the-route-in-the-emulator)). No real one has been
converted.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the S20's spare app slot through Sonoff's own
updater, as Sonoff's updates do, reads the whole flash, checks the device
will start its Sonoff firmware next (choosing it again where it would not),
and restarts it into it, settings and pairing kept: shown in the
emulator on the S20's own 3.8.2, the device back online at its eWeLink stub
([how](research.md#a-readout-in-the-emulator)). The copy sent in has the
Wi-Fi, the eWeLink identity and the MACs taken out of everything the
firmware keeps them in, and the chip seal made again for a made-up MAC
([`tools/espressif/esp8266_scrub.py`](../../tools/espressif/esp8266_scrub.py)).
An S20 on a Sonoff version before 3.4.0 is to be updated in the eWeLink app
first: the tool says so, and sends it nothing
([why](research.md#on-sonoffs-earlier-versions)).
The installer it sends is the one published in
[`artifacts/`](../../artifacts/README.md), checked against its hash first.

A power cut at the wrong moment leaves the device unable to start, to be
written again over a serial connection: once, for a second or two, as the
installer writes Tasmota's or ESPHome's first sector; and by way of Tasmota lite once
more, for the few seconds Tasmota's bootloader takes to copy the full build
over lite ([the power-cut table](../../docs/espressif-research.md#starting-an-app-at-any-link-esp8266)).
A cut at any other time is carried on from by running the tool again.

## The device

Sonoff's smart plug on an ESP8266 with 1 MB of flash, its Sonoff firmware
started by Sonoff's boot.bin rather than a partition table
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266 |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB |
| Stock model | `PSA-B01-GL`, which readouts sent in show on the original S26, the S26R1 ([their page](../sonoff-s26/README.md)) and the [SV](../sonoff-sv/README.md) too (readouts show the [S26R2](../sonoff-s26r2/README.md), product `S26R2`, with `PSF-B01-GL`): only eWeLink's product model `S20`, which real S20s' readouts carry, says a device is an S20 |
| Relay | GPIO12 |
| Status LED | GPIO13, inverted |
| Button | GPIO0 |

Pins from Tasmota's own Sonoff S2X module, which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows.

Readouts sent in show a device with the product model `SONOFF` and the
firmware model `ITA-GZ1-GL`, which the S20's firmware also names.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on - is carried across **from Sonoff's firmware to Tasmota or ESPHome**, and the
end of the run says so. After a power cut Sonoff's firmware leaves such a relay off;
**on Tasmota and ESPHome one that was on comes back on**, for its whole time again.
[What happens to your device](../../docs/what-happens.md#inching) says how to have it
stay off, how to change its time on each, and what the run says of a time it cannot
carry.

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own
  Sonoff S2X module's pins, which in 16.0.0 are its Sonoff Basic template's
  (`tasmota_template.h`), so its base, Sonoff Basic, is the module's own. The
  full build is written raw from the installer's high link; where it does
  not fit there, or boot.bin is not one the tool knows, Tasmota lite goes on
  first and takes the full build as its own update
  ([`routes/esp8266/tasmota.py`](../../tools/autoflash/routes/esp8266/tasmota.py)).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), built on Arduino's core into
  one image, eboot then the app, which the installer writes raw, as it
  writes Tasmota, your Wi-Fi written into it
  ([`routes/esp8266/esphome.py`](../../tools/autoflash/routes/esp8266/esphome.py)):
  from its high link, or, where boot.bin is not one the tool knows, from
  Sonoff's second app slot (user2, 0x81000), below which this project's
  453,312-byte ESPHome ends, as Tasmota lite does; the installer moves
  there first where it runs from the first slot. There is no ESPHome lite,
  so an ESPHome that would end past user2, or leave its own update too
  little room, is refused before the installer is sent. What it reports,
  and where it sits in the flash, in [`esphome.md`](esphome.md). ESPHome cannot
  follow through Tasmota's own update page: official Tasmota leaves 360,448
  bytes to stage an update in, under this project's 453,312-byte ESPHome,
  which holds no Wi-Fi until the tool writes yours into it. Installed
  with the device's Sonoff identity kept, ESPHome's preferences are
  written afresh, so a relay state or power-on choice an ESPHome on the
  device saved before - one from an earlier conversion, say - starts again
  from its default.
- **Flash layout**: Sonoff's 1 MB one under boot.bin, two app slots of
  512 KB; the tool reads where each part is from the device and the
  installer's build (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
- **Calibration**: none, as it has no meter.
- **Back to Sonoff** (`--firmware sonoff` on a device the tool converted):
  the installer goes in as Tasmota's or ESPHome's own update, and writes
  back the backup the tool took first, the device's whole flash, boot.bin
  last ([`routes/esp8266/sonoff.py`](../../tools/autoflash/routes/esp8266/sonoff.py)).
  Tasmota fetches the installer from your computer, so the device has to
  reach it; if your computer's firewall is on, the tool first adds a
  temporary rule for the device. Where it cannot, the run stops, Tasmota as
  it was.
  The tool refuses a backup sealed for another chip: a seal in the flash
  binds Sonoff's firmware to its chip. One with no seal, as some devices have
  none, goes back on the chip the device's MAC names. With no backup on the computer -
  another computer, or a fresh copy of the tool - it puts Sonoff's firmware
  back as eWeLink offers it to the device, with the identity the device
  keeps in Tasmota's Rule3 or at the end of ESPHome's preferences - the
  same record an ESP32 keeps in a sector of its own - or else its eWeLink
  account's record of it, the seal made for its chip
  ([how](../../docs/espressif-research.md#keeping-the-identity-on-an-esp8266)).
  On Tasmota with no web password, anyone on your network can read Rule3,
  and with it your device's id and its factory key, which is also its LAN
  key (what eWeLink's app controls it with on your network once it is back
  on Sonoff's firmware), as they could already flash the device: set a
  Tasmota web password, and don't post a Tasmota configuration backup.
  As that rests on eWeLink still offering the firmware, nothing writes
  over Sonoff's firmware until the backup is kept, or you choose to go on
  without one (`--no-backup`, or the answer when it will not come). An
  unattended run whose backup failed stops there, Sonoff's firmware
  untouched. A power cut leaves the device unable to start twice on the
  way back: while Tasmota's or ESPHome's bootloader copies the installer
  over it, a few seconds, and as boot.bin goes back, a second or two.
  Going between Tasmota and ESPHome is not built: go back to Sonoff's
  firmware first.
- **How it is converted**: through this tool's installer, as the other
  devices are, on the ESP8266's own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).

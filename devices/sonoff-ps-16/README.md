# Sonoff PS-16

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-ps-16.json)](README.md)

## Where it stops

The device eWeLink calls `PS-16` reports Sonoff's firmware `PSF-B01-GL`
3.7.6, and eWeLink offers it the [S26R2's](../sonoff-s26r2/README.md) build
of that firmware, 3.8.2, the S20's version under another model name. The
tool takes it the S20's way: its routes to Tasmota and to ESPHome, and back
to Sonoff's firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops),
with this device's own template and ESPHome. No real one has been converted,
and of a real one only a first stage has been sent in.

**No source names its pins.** The pins the tool gives it are inferred from
the Sonoff firmware it reports ([how](#the-device)). A readout leaves
it on Sonoff's firmware, so they matter only once it is converted; a real
one's readout, or a photo of its board, is what would settle them.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not a PS-16's own flash: the 3.8.2 eWeLink offers a
PS-16, the S26R2's own, on an S26R2's flash that FlashDumps publishes (its
boot.bin, its stores, its radio calibration), with its account at the stub
naming its product `PS-16`; and again with a 3.7.6 of that build in its
place, a BASICR2's, as a PS-16 reports 3.7.6. So what it shows is that
the tool takes a device eWeLink calls a PS-16 as this one, and reads it out
and leaves it on Sonoff's firmware as it does the S20, from 3.7.6 as from
3.8.2. No PS-16's whole flash is published: a real one's readout is the
first on its boot.bin, its flash chip and the app it runs. The emulator does
not show the device's hardware: its button, its relay or its LEDs.

## The device

A socket eWeLink switches on and off as one channel, as the sources below
describe what eWeLink calls a `PS-16`, on an ESP8285, an ESP8266 with its
1 MB flash inside the chip, its Sonoff firmware started by Sonoff's
boot.bin rather than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).
[The Homey eWeLink app](https://github.com/Maxmudjon/com.maxmudjon.ewelink/blob/1ccba19324e904fe04afb7568d182b01cb994f04/drivers/coolkit-outdoor-socket/driver.js)
takes the model `PS-16` alone in a driver of its own, "Coolkit Outdoor
Socket": a socket it only switches on and off, with a network LED setting,
and no power reading. `PS-16` is a name more than one maker sells sockets
under, paired in eWeLink, with a suffix to it. Of those, the two that
sources describe, an EJLink `PS-16-M` and an Eachen `PS-16-NE`, are indoor
sockets rated 10 A; the `PS-16-WPE` listing behind this page's earlier
16 A could not be read again. What the "16" stands for, and the rating of a
device eWeLink calls `PS-16`, are not known, nor which of these report the
product model `PS-16` ([research](research.md#what-it-is)). SonoffLAN's device list,
Blakadder's templates, ESPHome's device pages and FlashDumps have no PS-16
(searched 9 December 2026); Blakadder's and Tasmota's PS-16-DZ is a dimmer
with a second chip, another device.

| | |
|---|---|
| Chip | ESP8285, as the PSF-B01 module its firmware model names has ([its datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf)); [a PS-16-M's teardown](https://www.elektroda.com/rtvforum/topic3728094.html) shows one soldered directly to its board, not that module |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B01-GL`, the [S26R2's](../sonoff-s26r2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `PS-16` in [the first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name), says a device is a PS-16 |
| Product models | `PS-16` |
| Relay | GPIO12, inferred |
| Status LED | GPIO13, inverted, inferred |
| Button | GPIO0, inferred |
| Meter | none: no source gives it one |

Pins from no source about the PS-16: they are inferred. eWeLink's record
of a PS-16 gives the firmware model `PSF-B01-GL` and the version 3.7.6: the
name Sonoff's app `FWSW-0185` calls itself, against which it checks the
model stored in the device ([research](research.md#its-sonoff-firmware)).
That ties the device to that app, not to a board. That eWeLink offers it
that app's 3.8.2 adds nothing: eWeLink offers firmware by model name, and
offers the same file to the [G1](../sonoff-g1/README.md#the-device), a
switch Itead says reaches eWeLink over GPRS. The kinds on `PSF-B01-GL`
whose pages cite a source for their pins (the kinds are in
[`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py)) all have the
S20's button, relay and LED: button GPIO0, relay GPIO12, LED GPIO13
inverted. So the tool's Tasmota template and ESPHome give the PS-16 those,
and the S20's GPIO1 to GPIO3 free. That
assumes the app fixes its pins in the build, and that a board made to run
it is wired for them; neither has been checked. For the PS-16 it is weaker
still: `PS-16` is a name third-party makers use, and the one board seen, a
PS-16-M's, has a bare ESP8285, not the PSF-B01 module, so its maker drew
its own board. If a real one's board differs, Tasmota or ESPHome would
start on it with its relay or button on the wrong pin; its Sonoff firmware,
and a readout, are not affected.

No source gives it a power meter: the Homey app reads none from it, and the
PS-16-M's teardown on Elektroda found none on its board. Its LEDs are not
known: that teardown saw a lit button that flashes green while pairing and
a blue LED on with the relay, but not which pins drive them.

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
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): the pins
  above, written as on the [S20](../sonoff-s20/README.md#files).
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the S20's config under this
  device's name, built on Arduino's core into one image, eboot then the
  app, which the installer writes raw as on the S20. Its flash mode is DOUT,
  as Sonoff's own boot.bin on an S26R2 is set. What it reports, and where it
  sits in the flash, in [`esphome.md`](esphome.md).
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

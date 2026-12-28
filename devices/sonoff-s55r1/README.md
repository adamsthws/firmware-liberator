# Sonoff S55

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-s55r1.json)](README.md)

## Where it stops

The device eWeLink calls `S55R1` reports Sonoff's firmware `PSF-B01-GL`
3.3.0, the name the [S26R2's](../sonoff-s26r2/README.md) build of that
firmware calls itself, whose 3.8.2 eWeLink offers the devices on
`PSF-B01-GL`: the S20's version under another model name. The tool takes it
the S20's way: its routes to Tasmota and to ESPHome, and back to Sonoff's
firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops), with
this device's own template and ESPHome. No real one has been converted, and
of a real one only a first stage has been sent in.

**Its pins are Blakadder's for the S55.** No source names the product model
`S55R1`: that it is that S55 is read from its name ([more](#the-device)).
A readout leaves it on Sonoff's firmware, so the
pins matter only once it is converted; a real one's readout, or a photo of
its board, is what would settle them.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not an S55's own flash: the S26R2's 3.8.2, on an S26R2's
flash that FlashDumps publishes (its boot.bin, its stores, its radio
calibration), with its account at the stub naming its product `S55R1`.
So what it shows is that the tool takes a device eWeLink calls an S55R1 as
this one, and reads it out and leaves it on Sonoff's firmware as it does
the S20, from 3.8.2; and again with a 3.5.0 of that build, the earliest
published, a Sonoff Touch's, in its place. No app of the 3.3.0 an S55R1
reports is published, so none was run, and one on it is to be updated in the
eWeLink app first: the tool sends nothing to a device on a version before 3.4.0,
as it cannot tell where that keeps the Wi-Fi and the identity
([why](../../docs/espressif-research.md#sonoffs-earlier-record-esp8266)). No S55's whole flash is published
either: a real one's readout is the first on its boot.bin, its flash chip
and the app it runs.
The emulator does not show the device's hardware: its button, its relay or
its LED.

## The device

An outdoor socket, weatherproof to IP55, which eWeLink switches on and off
as one channel, sold in six regional versions, `S55TPB` (US) to `S55TPI`
(AU), rated 10, 13 or 16 A by region
([CNX Software](https://www.cnx-software.com/2019/08/20/sonoff-s55-waterproof-wifi-smart-sockets-are-offered-in-six-regional-variants/)).
Its chip is taken to be an ESP8285, an ESP8266 with its 1 MB flash inside
the chip, as the PSF-B01 module its firmware model names has. Its Sonoff
firmware is started by Sonoff's boot.bin rather than a partition table, as
the S20's ([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8285, as the PSF-B01 module its firmware model names has ([its datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf)); no source seen shows its board |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B01-GL`, the [S26R2's](../sonoff-s26r2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `S55R1` in [the first stage sent in](../../docs/espressif-research.md#learning-the-firmware-name), says a device is an S55 |
| Product models | `S55R1` |
| Relay | GPIO12 |
| Status LED | GPIO13, inverted |
| Button | GPIO0 |
| Meter | none: no source gives it one |

Pins from [Blakadder's template for the Sonoff S55](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_S55)
(added in July 2019, on Tasmota's Sonoff Basic module), which Tasmota's own
list of templates carries too, among its wall outlets
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)):
button GPIO0, relay GPIO12, LED GPIO13 inverted, GPIO1, GPIO3 and GPIO4
free, which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows. Its button, relay and
LED are the S20's; it leaves GPIO4 free where the S20's leaves GPIO2.
Two people who ran ESPHome on an S55 posted the same button, relay and
LED, a blue one, in
[a Home Assistant forum thread](https://community.home-assistant.io/t/sonoff-s55-with-esphome/137081)
(October 2019 and September 2020), its LED pin taken from the Tasmota
template; a third, flashing ESPHome over serial in January 2025, found the
button put the chip in its boot mode, as on GPIO0. Its FCC filing
(`2APN5-S55`) has internal photos of its board, which were not read
([research](research.md#what-it-is)).

None of these names the product model `S55R1`, nor a revision of the S55:
they are about the S55, and that a device eWeLink calls `S55R1` is the S55
they describe is read from its name. If it is another board, Tasmota or
ESPHome would start on it with its relay or button on the wrong pin; its
Sonoff firmware, and a readout, are not affected. The S20's button, relay
and LED are in keeping with the firmware it reports: the other kinds on
`PSF-B01-GL` whose pages cite a source for their pins have them too (GPIO0,
GPIO12, GPIO13 inverted).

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

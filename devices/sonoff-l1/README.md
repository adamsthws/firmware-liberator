# Sonoff L1

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-l1.json)](README.md)

## Where it stops

The device eWeLink calls `L1` reports Sonoff's firmware `PSF-BTA-GL`, a build
of its own (`FWTRX-TA85`), of which eWeLink offers it 3.4.3. The tool takes it
the S20's way: its routes to Tasmota and to ESPHome, and back to Sonoff's
firmware, are the [S20's](../sonoff-s20/README.md#where-it-stops), with this
device's own template and ESPHome. No real one has been converted, and of real
ones only first stages have been sent in.

**Its lights are driven by a second chip, which the tool leaves alone.** An
ESP does the Wi-Fi. The other chip drives the strip, hears the infrared remote
and runs the effects, on firmware of its own, and the two speak over a serial
line. The tool replaces only the ESP's firmware. The emulator has no such
chip, so it shows what each firmware tells the chip, not a strip lit.

**Not every L1 has an ESP.** Blakadder's page warns that since April 2020 some
have another maker's chip (Altobeam), which cannot run Tasmota. The tool goes
by the firmware model: an `L1` on any other than `PSF-BTA-GL` is sent nothing,
and a readout of it records only what eWeLink says of it. That one with the
other chip names another model is inferred: what eWeLink offers under
`PSF-BTA-GL` runs on an ESP8266 or ESP8285 alone
([sources](research.md#its-other-chip)).

**What you lose, and what you keep,** once it is converted, is on
[this page below](#its-remote-effects-and-music). The main things: timers and
scenes you made in eWeLink stop until you make them again, and on ESPHome the
strip has colours and brightness but no effects or music mode.

**Its pins are those Tasmota gives it** ([more](#the-device)). None was checked
on a real one by this project.

**The L1 Lite, L2 and L3 are not this device.** Blakadder says the L1 Lite
has the same controller, but no readout has shown what eWeLink calls one, so
only the product model `L1` is taken. The L2 and L3 have other chips.

**A readout is wanted** ([`docs/readouts.md`](../../docs/readouts.md)): the
tool's installer goes into the device's spare app slot through Sonoff's own
updater, as Sonoff's updates do, reads the whole flash, checks the device will
start its Sonoff firmware next (choosing it again where it would not), and
restarts it into it, settings and pairing kept. The copy sent in has the
Wi-Fi, the eWeLink identity and the MACs taken out, as the S20's has, and the
place where this firmware may leave your timers erased
([why](research.md#what-it-keeps-of-yours)).

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not an L1's own flash: the 3.4.3 eWeLink offers an `L1`, on
the S26R2's published flash, with its account at the stub naming its product
`L1`. So what it shows is that the tool takes a device eWeLink calls that as
this one, and reads it out and leaves it on Sonoff's firmware as it does the
S20. There it also went to Tasmota and to ESPHome and back from each, and each
of the three firmwares, its light switched off and on, told the second chip so
in the same form of text. The emulator does not show the device's hardware: its
strip, its remote or its LED.

## The device

An RGB light strip with a Wi-Fi controller and an infrared remote. It has no
relay and no meter. Its Sonoff firmware is started by Sonoff's boot.bin rather
than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8285, by owners who opened one ([sources](research.md#what-it-is)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB |
| Stock model | `PSF-BTA-GL`; eWeLink's product model says a device is this one |
| Product models | `L1` |
| LED chip | a Nuvoton microcontroller, by Tasmota's author |
| Serial line to it | GPIO1 (out) and GPIO3 (in), 19200 baud |
| Status LED | GPIO13, inverted |
| Button | none named by any source: its remote starts pairing |
| Input | 5 to 24 V DC to the controller, 144 W, by Itead's page |
| Relay | none |
| Meter | none |

Pins from [Tasmota's own list of templates](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)
(16.0.0, `Sonoff L1`), on its Sonoff L1 module, which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows whole.
[Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_L1)
has the same. ESPHome has no page for it.

### Its remote, effects and music

The second chip is not touched, so what it does by itself it is expected to go
on doing: its owners on Tasmota report the remote working
([sources](research.md#the-second-chip)). What changes is what the ESP asks of
it.

- **On Tasmota**, you switch the strip and set its colour and brightness, the
  remote's changes show in Tasmota, and `L1MusicSync` turns the music mode on,
  with its sensitivity and speed. The other effects eWeLink offers have no
  command in Tasmota's driver, which has Tasmota's own schemes instead.
- **On ESPHome**, you switch the strip and set its colour and brightness, and
  its config follows what the remote changes. It asks for no effect and no
  music mode: ESPHome has no component for this chip, and this project's
  config speaks to it only that far ([more](esphome.md#what-it-reports)).
- **Pairing with the remote** (its power button held 5 seconds, by an owner's
  account) is something the chip asks of Sonoff's firmware. Neither Tasmota's
  driver nor the ESPHome here acts on it.
- **Timers and scenes** made in eWeLink are not carried across. Make them
  again in Tasmota or Home Assistant.

Some owners had colours change by themselves, or not at all, on Tasmota of 2020
and 2021, with some versions of the second chip's firmware; the second has since
been fixed ([what they saw](research.md#the-second-chip)).

## Files

- **Tasmota**: the official release, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py): Tasmota's own
  for the L1, on its Sonoff L1 module (`TASMOTA_L1`), whose driver speaks to
  the second chip and keeps Tasmota's log off its line.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), with a light that tells the
  second chip what to show in place of the S20's relay, built on Arduino's core
  into one image, eboot then the app, which the installer writes raw as on the
  S20. What it reports, and where it sits in the flash, in
  [`esphome.md`](esphome.md).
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

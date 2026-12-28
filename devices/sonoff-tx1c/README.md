# Sonoff TX 1-gang

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-tx1c.json)](README.md)

## Where it stops

The TX 1-gang, which eWeLink calls `TX1C`, runs the
[S26R2's](../sonoff-s26r2/README.md) build of Sonoff's firmware, the S20's
version under another model name, and the tool takes it the S20's way: its
routes to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, nor read out.

**A readout is safe, and wanted** ([`docs/readouts.md`](../../docs/readouts.md)):
the tool's installer goes into the device's spare app slot through Sonoff's
own updater, as Sonoff's updates do, reads the whole flash, checks the
device will start its Sonoff firmware next (choosing it again where it
would not), and restarts it into it, settings and pairing kept. The copy
sent in has the Wi-Fi, the eWeLink identity and the MACs taken out, as the
S20's has.

That was shown in the emulator ([how](research.md#in-the-emulator)), on a
test copy that is not a TX1C's own flash: the 3.8.2 eWeLink offers a TX1C,
the S26R2's own, on an S26R2's flash that FlashDumps publishes (its
boot.bin, its stores, its radio calibration), with its account at the stub
naming its product `TX1C`. So what it shows is that the tool takes a device
eWeLink calls a TX1C as this one, and reads it out and leaves it on Sonoff's
firmware as it does the S20. No TX1C's whole flash is published: a real
one's readout is the first on its boot.bin and flash chip. The emulator
does not show the device's hardware: its touch panel, its relay or its LED.

## The device

Sonoff's TX series wall switch with one gang, a touch panel in place of a
button, on an ESP8285, an ESP8266 with its 1 MB flash inside the chip, its
Sonoff firmware started by Sonoff's boot.bin rather than a partition table,
as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).
Sonoff sells the one-gang as the T0, T1, T2, T3 and T4 (`T0EU1C` and the
like), the T1, T2 and T3 taking 433 MHz remotes too, as the shops
Blakadder's pages link describe them, and the T4EU1C needing no neutral
wire, as its Blakadder title says. Which of them a device eWeLink calls
`TX1C` is, no source seen says; their pins are the same.

| | |
|---|---|
| Chip | ESP8285 (Tasmota's Sonoff T1 1CH module, in [Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h); [the PSF-B01 module's datasheet](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/Coolkit-PSF-B01-GL_C168936.pdf)) |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, inside the chip |
| Stock model | `PSF-B01-GL`, the [S26R2's](../sonoff-s26r2/README.md), which other devices' firmware reports too (each device's page in [the list of devices](../README.md) gives its stock model): only eWeLink's product model, `TX1C` in [readouts sent in](../../docs/espressif-research.md#learning-the-firmware-name), says a device is a TX 1-gang |
| Product models | `TX1C` |
| Relay | GPIO12, which lights a blue LED too |
| Status LED | GPIO13, inverted |
| Button | GPIO0, the touch panel |

Pins from Blakadder's templates for the TX one-gang, each the same:
[T0](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T0EU1C),
[T1](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T1EU1C),
[T2](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T2EU1C),
[T3](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T3EU1C)
and [T4](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TX-T4EU1C)
(models `T0EU1C` to `T4EU1C`, on Tasmota's Sonoff T1 1CH module): touch
panel GPIO0, relay GPIO12, LED GPIO13 inverted, GPIO1 to GPIO3 free, the
S20's, which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows. Tasmota's own Sonoff
T1 1CH module (`tasmota_template.h` in
[Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/include/tasmota_template.h))
has the same, and ESPHome's pages for the earlier T1 touch switches, its
[R1](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-T2-T3/index.md)
and [R2](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-T1-R2/index.md),
give the one-gang the same touch panel, relay and status LED. No source
seen gives the 433 MHz receiver a pin on the ESP8285.

The LED on GPIO13 does something different on each firmware. Sonoff's
firmware makes it the Wi-Fi LED, its flashes saying how the device's
network is ([the T0's manual](https://www.manualslib.com/manual/3759633/Sonoff-T0.html),
[Sonoff's guide to its LEDs](https://sonoff.tech/blogs/news/blink-blink-sonoff-product-is-talking-to-you)).
ESPHome makes it its status LED, dark unless there is a warning or an
error. Tasmota lights it while the relay is on, as its `LedState` setting
starts (`APP_LEDSTATE` in `my_user_config.h`): the tool's template is on
Tasmota's Sonoff Basic module (the kind's `tasmota_base`). Blakadder's templates
are on the T1 1CH module instead, for which Tasmota lights it while the
relay is off, to find the switch in the dark
([`support_tasmota.ino`](https://github.com/arendst/Tasmota/blob/v16.0.0/tasmota/tasmota_support/support_tasmota.ino#L1370-L1376),
the module a template is on taken from its base as `support.ino`'s
`SetModuleType` does).

### Touches nobody made

**Do not connect a motor, a heater or anything else that is unsafe if it starts
or stops with nobody there.** Owners of the earlier T1 wall switches, one-gangs
among them, had relays switch on Tasmota with nobody touching them
([Tasmota #5449](https://github.com/arendst/Tasmota/issues/5449), 2019 to 2022),
and some with a three-gang on Sonoff's own firmware too. Tasmota's author closed
it as a hardware matter. Two owners there wrote of a TX one-gang, a `T2EU1C`:
one's did it on Tasmota but not on Sonoff's firmware, the other's, newly fitted,
had not. Several owners said it ended with Tasmota 8.1, but one with a T3 EU had
it still on 9.3.1. Whether it happens on the Tasmota the tool installs, or on
this project's ESPHome, no source seen says.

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

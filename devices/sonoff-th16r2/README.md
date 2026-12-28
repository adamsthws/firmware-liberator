# Sonoff TH16 R2

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-th16r2.json)](README.md)

## Where it stops

The device eWeLink calls `TH16R2` reports Sonoff's firmware `PSA-BHA-GL`, a
build of its own (`FWSW-01TH`), some 3.4.1 and some 3.6.3 (first stages sent
in), and eWeLink offers it 3.6.3. The tool takes it the S20's way: its routes
to Tasmota and to ESPHome, and back to Sonoff's firmware, are the
[S20's](../sonoff-s20/README.md#where-it-stops), with this device's own
template and ESPHome. No real one has been converted, and of real ones only
first stages have been sent in.

**Its pins are the ones sources give the TH10 and TH16**
([more](#the-device)). No source that gives pins names an R2: that a device
eWeLink calls `TH16R2` is wired as they say rests on its name, and on its
reporting the firmware a published flash of a TH10 or TH16 holds. A readout
leaves the device on Sonoff's firmware, so the pins matter only once it is
converted.

**Once converted, the relay no longer follows the temperature or humidity.**
Sonoff's auto mode is part of Sonoff's firmware: read
[what that means for what you have on it](#auto-mode-stops-with-sonoffs-firmware)
first.

**A readout is safe for the device, and wanted**
([`docs/readouts.md`](../../docs/readouts.md)): the tool's installer goes into
the device's spare app slot through Sonoff's own updater, as Sonoff's updates
do, reads the whole flash, checks the device will start its Sonoff firmware
next (choosing it again where it would not), and restarts it into it, settings
and pairing kept. The copy sent in has the Wi-Fi, the eWeLink identity and the
MACs taken out, as the S20's has.

**Turn off or unplug a heater, or anything else auto mode looks after, before
a readout too.** Nothing follows the temperature while the installer runs: a
few minutes for a readout that finishes, longer for one that stops part way
([if one stops](../../docs/readouts.md#what-happens-to-your-device)). Leave
the load off until eWeLink shows the device online again and you have checked
in its app that auto mode is on, with your limits: whether it comes back by
itself is not known. In the emulator a relay that was on stayed on throughout,
and was on when Sonoff's firmware came back; what a real one's does meanwhile
is not known.

The readout was shown in the emulator ([how](research.md#in-the-emulator)), on
a test copy: the 3.6.3 eWeLink offers a `TH16R2`, on a flash FlashDumps
publishes as a TH10's or TH16's, of no stated revision, whose firmware is the
same build and names the same model, with its account at the stub naming its
product `TH16R2`; and again on that flash's own 3.5.0. So what it shows is that
the tool takes a device eWeLink calls a TH16R2 as this one, and reads it out
and leaves it on Sonoff's firmware as it does the S20. No app of the 3.4.1 some
report is published, so none was run. There it also went to Tasmota and to
ESPHome and back from each, its button switching its relay on each. The
emulator does not show the device's hardware: its button, its relay, its LED or
a sensor on its jack.

## The device

Sonoff's Wi-Fi switch for one circuit, rated 16 A on 90 to 250 V AC, with a
2.5 mm jack for a temperature or humidity sensor
([its specifications](https://www.sielcosistemi.com/download/sonoff_th16_specifications.pdf),
which name no revision). Not the [TH Elite 16A](../sonoff-th-elite-16a/README.md)
(`THR316D`), which has a display and an ESP32. Its Sonoff firmware is started
by Sonoff's boot.bin rather than a partition table, as the S20's
([how its update works](../../docs/espressif-research.md#the-update-path)).

| | |
|---|---|
| Chip | ESP8266, as Tasmota's page for the TH10 and TH16 has it |
| Firmware name | none: an ESP8266 update file has no wrapper |
| Flash | 1 MB, as the published flash of a TH10 or TH16 ([its flash](research.md#its-flash)) |
| Stock model | `PSA-BHA-GL`, which other THs' firmware reports too ([which](research.md#its-sonoff-firmware)): only eWeLink's product model, `TH16R2`, says a device is a TH16 R2 |
| Product models | `TH16R2` |
| Relay | GPIO12, a red LED with it |
| Status LED | GPIO13, blue, inverted |
| Button | GPIO0 |
| Sensor jack | data GPIO14 |
| Meter | none: no source gives it one |

Pins from [Blakadder's template for the Sonoff TH10/TH16](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_TH)
(at 30d9c9b1), which Tasmota's own list of templates carries too
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
and which the Tasmota template in
[`kinds.py`](../../tools/autoflash/kinds.py) follows.
[ESPHome's page for the TH10/TH16](https://github.com/esphome/esphome-devices/blob/a0dbbccd6f601c92c17ccdc2af97a0bb829eec94/src/docs/devices/Sonoff-TH10/index.md)
(at a0dbbccd) gives the same. The relay is a plain one, on while GPIO12 is
high: every source gives it one pin
([more](research.md#its-pins)).

If a `TH16R2` is another board than the one these describe, Tasmota or
ESPHome would start on it with its relay or button on the wrong pin; its
Sonoff firmware, and a readout, are not affected.

## Auto mode stops with Sonoff's firmware

In eWeLink's auto mode Sonoff's firmware on the device switches its relay as
the temperature or humidity passes the limits you set. A conversion takes that
away and carries none of your limits across: on Tasmota and on ESPHome the
relay switches from its button and over the network alone, and stays as it was
last switched, however hot or cold it gets.

- **Before you convert it**, turn off or unplug a heater, a cooler or
  anything else it must not leave on, and note your limits. A conversion
  also switches the relay over and back at its end, to check it
  ([when](../../docs/what-happens.md#at-the-end)).
- **After it**, set up your own rule, in Home Assistant or in Tasmota's own
  rules, before you connect the load again. A rule in Home Assistant stops
  working when Home Assistant or your Wi-Fi does, and the relay then stays as
  it is, on or off. Leave Tasmota's `Rule3` alone: the tool keeps the
  device's Sonoff identity there.
- **After a power cut**, the relay comes back as it was last switched, so a
  heater that was on comes on again
  ([more](../../docs/what-happens.md#after-a-power-cut)). To have it stay off,
  type `PowerOnState 0` in Tasmota's console, or set `Relay power-on state` to
  `Off` on ESPHome.
- **For a heater**, do not count on any such rule alone: keep a thermostat or
  a cut-out of its own on it.

## Its sensor

The jack takes one of several sensors. Sonoff's firmware tells eWeLink which
is plugged in; Tasmota and ESPHome have to be told:

| Sensor | On Tasmota, set GPIO14 to | On ESPHome |
|---|---|---|
| Si7021 | `SI7021`, or `GPIO14 1248` in its console | as installed |
| AM2301 | `AM2301`, or `GPIO14 1216` | [a change to its config](esphome.md#another-sensor) |
| DS18B20 (temperature only) | `DS18x20`, or `GPIO14 1312` | [a change to its config](esphome.md#another-sensor) |

- **Tasmota reads no sensor until you choose it**: on its web page, go to
  Configuration, then Module, and give GPIO14 your sensor, or type the command
  above in its console; it restarts. The tool leaves
  that pin free, as Blakadder's template does and as on the
  [TH Elites](../sonoff-th-elite/README.md).
- **ESPHome reads an Si7021**, as on the TH Elites. With another sensor, or
  none, its temperature and humidity say nothing, and its LED blinks.

The Si7021 meant is Sonoff's own for this jack, which answers on one wire, not
the bare I²C part ([Tasmota's page](https://github.com/tasmota/docs/blob/b52f59cd682eaab455c15b36df860493dd6d4b85/docs/devices/Sonoff-TH.md)).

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
  pins, written as on the [S20](../sonoff-s20/README.md#files). Blakadder's
  is on Tasmota's Sonoff TH module, which in 16.0.0 is Sonoff Basic's own
  template under another name, so the tool's is on Sonoff Basic.
- **ESPHome**: [`esphome.yaml`](esphome.yaml), the S20's config under this
  device's name, with its sensor, built on Arduino's core into one image,
  eboot then the app, which the installer writes raw as on the S20. Its flash
  mode is DOUT, the mode the S20's has, where Sonoff's boot.bin on the
  published flash is set to QIO: DOUT uses two of the lines QIO does. What it
  reports, and where it sits in the flash, in [`esphome.md`](esphome.md).
- **Flash layout**: Sonoff's 1 MB one under boot.bin, two app slots of
  512 KB, as the S20's; the tool reads where each part is from the device
  (`LAYOUTS` in
  [`tools/autoflash/routes/esp8266/images.py`](../../tools/autoflash/routes/esp8266/images.py)).
- **Calibration**: none, as no source gives it a meter.
- **Back to Sonoff** (`--firmware sonoff` on a device the tool converted):
  the installer writes back the backup the tool took first, the device's
  whole flash; with no backup, Sonoff's firmware as
  eWeLink offers it, with the identity the device keeps, as on the S20
  ([`routes/esp8266/sonoff.py`](../../tools/autoflash/routes/esp8266/sonoff.py)).
  Whether auto mode comes back with it is not known: check in the eWeLink app
  that it is on, with your limits, before you connect the load again.
- **How it is converted**: through this tool's installer, on the ESP8266's
  own route
  ([`tools/autoflash/routes/esp8266/`](../../tools/autoflash/routes/esp8266/__init__.py)).
  [`docs/adding-a-device.md`](../../docs/adding-a-device.md) says how a device
  is added.
- **Research**: what was found out about it, in [`research.md`](research.md).

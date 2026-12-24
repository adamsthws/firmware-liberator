# Sonoff TH Origin 16A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-thr316.json)](README.md)

## Where it stops

The tool turns a conversion of it down, and offers to read it out in full
([`docs/readouts.md`](../../docs/readouts.md)).

**While the device is read out, nothing follows the temperature or humidity.**
Sonoff's auto mode is part of Sonoff's firmware. If a heater, a boiler, a
cooler or anything else it must not leave on is wired to it, read
[what to do first](#auto-mode-stops-with-sonoffs-firmware).

**In the emulator:** a readout of its test copy comes out whole: all seven
stages complete, the flash read matching the device's own hash, and the
website's own code taking it as a THR316 on 1.3.0, under the firmware name
`FWSW-E32THR3-THR3-ESP32D0WDV3`. The device is then back on Sonoff's
firmware, starting from its `ota_0` slot and registering at the cloud stub
again as 1.3.0, and again after a power cycle and a second readout. The same
was seen on 1.0.2. A conversion is turned down with nothing written: the run
stops at the account's question, which lists the device as not supported.
Asked to take it all the same, as is done only in the emulator, the tool
converts it from 1.3.0 to Tasmota and to ESPHome, and from each to the other,
and on both its button switches its relay's pin. So it is the status that
holds the conversion back. Taken back from Tasmota, it started Sonoff's 1.3.0,
registered at the stub and answered there, and the run ended well.

Its Sonoff firmware is the [TH Elites'](../sonoff-th-elite/README.md): one
first stage sent in shows a `THR316` on 1.3.0, and the file eWeLink offers it
is byte for byte the published 1.3.0 for the THR320D. So its test copy in the
emulator is that file on the public dump of a THR320D, under a made-up
identity, found as a THR316 by its eWeLink product model; the one on 1.0.2 is
the dump's own firmware, which no `THR316` has been seen on. Such a copy shows
the firmware and the tool's path, not the device: no real one's partition
table, bootloader or factory data has been read. A readout of a real one would
show them. The emulator's button and relay are on the pins below, so a pass
there does not show that a real board has them.

## The device

Sonoff's thermostat switch with a socket for a sensor and no display, the
**THR316**. Sonoff's own page rates it 16 A at most, on 100 to 240 V AC
([THR316/THR320](https://help.sonoff.tech/docs/thr31620/)). Its stock model,
below, is also the [THR316D's](../sonoff-th-elite-16a/README.md), which has a
display and a dry contact, and the [THR320D's](../sonoff-th-elite/README.md),
whose main relay is a latching one on other pins: the tool takes a device for
this one only where eWeLink calls it a THR316. The TH Origin 20A (THR320) is
another device, with a latching relay in
[Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_THR320).

| | |
|---|---|
| Chip | ESP32: an ESP32-D0WD-V3 on [an owner's](https://cocoontech.com/threads/sonoff-thr316-origin.33232/) |
| Firmware name | `FWSW-E32THR3-THR3-ESP32D0WDV3` |
| Flash | 4 MB, as that owner's `esptool` read it |
| Stock model | `SN-ESP32D0-THR3-01` |
| Relay | GPIO21 |
| Dry contact | none ([how this is known](#it-has-no-dry-contact)) |
| LEDs | GPIO16 red, GPIO15 blue, GPIO13 green, inverted |
| Sensor socket | data GPIO25, power GPIO27 |
| Button | GPIO0, active low |

Pins from [Blakadder's template](https://github.com/blakadder/templates/blob/30d9c9b16014817641f83a0cf8f2f266a0dbaef2/_templates/sonoff_THR316)
(at 30d9c9b1), which Tasmota's own list carries too
([`TEMPLATES.md` in Tasmota 16.0.0](https://github.com/arendst/Tasmota/blob/v16.0.0/TEMPLATES.md)),
and [ESPHome's page](https://github.com/esphome/esphome-devices/blob/56eeef6f205b3aa0d7943c3710ba1f0ef0965f3a/src/docs/devices/Sonoff-THR316/index.md)
(at 56eeef6f), which agree. They are the THR316D's without its display's four
pins and its dry contact's one. The relay is taken to be a plain one, on while
GPIO21 is high, as both sources drive it from that pin alone; no source read
names the part.

On Sonoff's firmware the red LED is on with the relay, the blue one shows the
Wi-Fi and the green one is on with auto mode
([Sonoff's page](https://help.sonoff.tech/docs/thr31620/)).

### It has no dry contact

The TH Elites have a second output beside the sensor socket, a dry contact on
GPIO4, which Sonoff's firmware switches with the main relay. The TH Origin has
none, so nothing has to follow its relay after a conversion:

- [Sonoff's page for the TH Origin](https://help.sonoff.tech/docs/thr31620/)
  lists its parts, terminals and specifications without one. The same page
  [for the TH Elite](https://help.sonoff.tech/docs/thr316-20d) lists the
  "Dry contact interface" and its rating.
- Sonoff's manual for both, as
  [a shop publishes it](https://dwn.alza.cz/manual/115436), labels one on the
  TH Elite's drawing alone, and gives "Wet&Dry Contact" as the TH Elite's
  feature. Its table gives a rating for a dry contact without saying which
  models have one.
- Neither Blakadder's template nor ESPHome's page has anything on GPIO4.

Sonoff's firmware is the TH Elites', and drives GPIO4 with the relay whatever
the model
([how](../sonoff-th-elite/README.md#which-relay-sonoffs-firmware-drives)): in
the emulator, on this device's test copies too, a press of the button moved
GPIO21 and GPIO4 together, on 1.3.0 and on 1.0.2. On
a TH Origin that pin is taken to go nowhere: no source read shows its board.
The tool gives it no use on Tasmota or on ESPHome.

**If yours has a terminal block beside the sensor socket**, it is not the
device described here. Take off what is wired to that block before a readout,
do not convert the device, and
[open an issue](https://firmwareliberator.com/issues): once
converted nothing would switch that output, so a boiler on it would stay as it
is, on or off.

## Auto mode stops with Sonoff's firmware

In eWeLink's auto mode the device switches as the temperature or humidity
passes the limits you set
([Sonoff's page](https://help.sonoff.tech/docs/thr31620/)). Sonoff's firmware
on the device does that, the same firmware as the TH Elite 20A's
([how this is known](../sonoff-th-elite/README.md#where-its-auto-mode-runs)),
so it stops whenever that firmware is not running.

- **Before a readout**, disconnect a heater, a cooler or anything else it must
  not leave on, and note your limits. What the relay does while the tool's
  reading program runs is not known. A readout that stops part way takes
  longer, so leave the load off until eWeLink shows the device online again
  ([if one stops](../../docs/readouts.md#what-happens-to-your-device)).
- **After it, or after a return to Sonoff's firmware**, check in the eWeLink
  app that auto mode is on, with your limits, before you connect the load
  again: whether it comes back by itself is not known.
- **Before a conversion**, once the tool offers one, disconnect the load too:
  during the run nothing follows the temperature, and at its end the tool
  switches the relay over and back, to check it
  ([when](../../docs/what-happens.md#at-the-end)).
- **On Tasmota or this project's ESPHome**, nothing follows the temperature
  until you set up a rule of your own, and your limits are not carried across.
  The relay stays as it was last switched, on or off, however hot or cold it
  gets. Pressing the button twice, which turns auto mode on or off on Sonoff's
  firmware, does not there: on Tasmota it switches nothing, on ESPHome the relay
  over and back. Set up your rule, and see it work, before you
  connect the load. One in Home Assistant does nothing while Home Assistant or
  your Wi-Fi is down.
- **After a power cut**, the relay comes back as it was last switched, so a
  heater that was on comes on again
  ([more](../../docs/what-happens.md#after-a-power-cut)). To have it stay off,
  type `PowerOnState 0` in Tasmota's console, or set `Relay power-on state` to
  `Off` on ESPHome.
- **For a heater**, do not count on any such rule alone: keep a thermostat or
  a cut-out of its own on it.

## Its sensor

The socket (RJ9, also called 4P4C) takes one sensor. Tasmota and ESPHome have
to be told which:

| Sensor | On Tasmota, set GPIO25 to | On ESPHome |
|---|---|---|
| THS01 | `SI7021`, or `GPIO25 1248` in its console | as installed |
| DS18B20 (temperature only) | `DS18x20`, or `GPIO25 1312` | [a change to its config](esphome.md#another-sensor) |

GPIO25 is on Tasmota's web page under Configuration, then Module. Some owners
of a THS01 had readings on Tasmota that came and went, which `DhtDelay 500,40`
put right for one of them
([Tasmota #16841](https://github.com/arendst/Tasmota/discussions/16841)); others
had none at all. Tasmota forgets that setting at every restart, so a power cut
would undo it: have a rule give it each time, in a rule set you do not use,
`Rule1 ON System#Init DO DhtDelay 500,40 ENDON`, then `Rule1 1`.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on, or on after it goes off - is carried across **from Sonoff's firmware to
Tasmota**, and the end of the run says so. It is not carried across to ESPHome:
set it there yourself, with `Relay inching`.
[What happens to your device](../../docs/what-happens.md#inching) says how to set
and change it, and what the run says of a time it cannot carry.

**If auto mode was on**, a relay set to come on by itself is not carried across, and
the end of the run says so: auto mode stops with Sonoff's firmware
([more](#auto-mode-stops-with-sonoffs-firmware)), so a heater would come back on
with nothing to turn it off. One set to go off by itself is carried across.

## Files

- **Tasmota**: the official release, unchanged, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py).
- **ESPHome**: [`esphome.yaml`](esphome.yaml); [`esphome.md`](esphome.md) says
  what it reports.
- **Flash layout**: expected to be the TH Elite 20A's
  ([`artifacts/sonoff-th-elite-partition-table.bin`](../../artifacts/README.md));
  a device laid out otherwise stops the run before anything is written.
- **Calibration**: none, as it has no meter.
- **Back to Sonoff**: the tool writes back the device's own backup, taken before
  anything of Sonoff's is written over; without it, Sonoff's official firmware for
  it, with the identity the device keeps or your eWeLink account holds
  ([how](../../docs/what-happens.md#changing-firmware-later)). Then
  [check auto mode](#auto-mode-stops-with-sonoffs-firmware) before you connect
  the load again.
- **How it is converted**: not yet ([where it stops](#where-it-stops)). The route
  is the S60's ([`docs/what-happens.md`](../../docs/what-happens.md)), with the
  firmware for its chip. [`docs/adding-a-device.md`](../../docs/adding-a-device.md)
  says how a device is added.

# Sonoff TH Elite 16A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-th-elite-16a.json)](README.md)

## Where it stops

The tool turns a conversion of it down, and offers to read it out in full
([`docs/readouts.md`](../../docs/readouts.md)).

**While the device is read out, nothing follows the temperature or humidity.**
Sonoff's auto mode is part of Sonoff's firmware. If a heater, a boiler, a
cooler or anything else it must not leave on is wired to it, read
[what to do first](#auto-mode-stops-with-sonoffs-firmware).

**In the emulator:** a readout of its test copy comes out whole: all seven
stages complete, the flash read matching the device's own hash, and the
website's own code taking it as a THR316D on 1.3.0, under the firmware name
`FWSW-E32THR3-THR3-ESP32D0WDV3`. The device is then back on Sonoff's
firmware, starting from its `ota_0` slot and registering at the cloud stub
again as 1.3.0, and again after a power cycle. A conversion is turned down
with nothing written, and the stub serves no update: the run stops at the
account's question, which lists the device as not supported.

It runs the same Sonoff firmware as the [TH Elite 20A](../sonoff-th-elite/README.md),
which the tool converts, and that firmware drives both models' relays alike
([how](../sonoff-th-elite/README.md#which-relay-sonoffs-firmware-drives)). So
its test copy in the emulator is the 20A's: eWeLink's 1.3.0 update for both
on the public dump of a THR320D, under a made-up identity, found as a THR316D
by its eWeLink product model. It starts there and comes online at the cloud
stub, registering as 1.3.0, once the stub names the time zone it is told
([why](../../docs/cloud-stub.md#the-time-zones-name)). Such a copy shows the
firmware and the tool's path, not the device: no real one's partition table, bootloader or factory data
has been read. A readout of a real one would show them.

## The device

Sonoff's thermostat switch with a socket for a sensor and a display, the
**THR316D**, rated 16 A. Its stock model, below, is also the THR320D's,
whose main relay is a latching one on other pins, and the
[THR316's](../sonoff-thr316/README.md), which has no display and no dry
contact: the tool takes a device for this one only where eWeLink calls it a
THR316D.
[Sonoff's post on the TH Elite](https://sonoff.tech/blogs/news/th-elite-smart-temperature-and-humidity-control-switch)
says both are based on ESP32, and their firmware's name agrees.

| | |
|---|---|
| Chip | ESP32 |
| Firmware name | `FWSW-E32THR3-THR3-ESP32D0WDV3` |
| Flash | not known: no real one has been read |
| Stock model | `SN-ESP32D0-THR3-01` |
| Main relay | GPIO21 |
| Dry contact | GPIO4 |
| LEDs | GPIO16, GPIO15, GPIO13, inverted |
| Display | TM1621: CS GPIO17, data GPIO5, read GPIO23, write GPIO18 |
| Sensor socket | data GPIO25, power GPIO27 |
| Button | GPIO0, active low |

Pins from [Blakadder's template](https://templates.blakadder.com/sonoff_THR316D.html),
the THR320D's but for the main relay, which Sonoff's firmware drives on GPIO21
too. No ESPHome page for it is published.
[Sonoff's help page](https://help.sonoff.tech/docs/thr316-20d) gives both
models the dry contact output.

## Auto mode stops with Sonoff's firmware

In eWeLink's auto mode the device switches as the temperature or humidity
passes the limits you set
([Sonoff's help page](https://help.sonoff.tech/docs/thr316-20d)). Sonoff's
firmware on the device does that, the same firmware as the TH Elite 20A's
([how this is known](../sonoff-th-elite/README.md#where-its-auto-mode-runs)),
so it stops whenever that firmware is not running.

- **Before a readout**, disconnect a heater, a cooler or anything else it must
  not leave on, from the main relay and from the dry contact, and note your
  limits. What the two do while the tool's reading program runs is not known.
  A readout that stops part way takes longer, so leave the load off until
  eWeLink shows the device online again
  ([if one stops](../../docs/readouts.md#what-happens-to-your-device)).
- **After it, or after a return to Sonoff's firmware**, check in the eWeLink
  app that auto mode is on, with your limits, before you connect the load
  again: whether it comes back by itself is not known.
- **On Tasmota or this project's ESPHome**, nothing follows the temperature
  until you set up a rule of your own, and your limits are not carried across.
  The main relay stays as last switched, and the dry contact follows it, as on
  Sonoff's firmware, until you separate the two
  ([how](../sonoff-th-elite/README.md#the-dry-contact-follows-the-main-relay),
  as on the TH Elite 20A, and what pressing the button twice does). After a
  power cut the main relay comes back as it was last switched, on if it was
  on, unless you set otherwise
  ([how](../../docs/what-happens.md#after-a-power-cut)), and the dry contact
  with it. At the end of a conversion the tool switches the main relay over
  and back, and the dry contact moves with it. Set up your rule before you
  connect the load. One in Home Assistant does nothing while Home Assistant or
  your Wi-Fi is down.
- **For a heater**, do not count on any such rule alone: keep a thermostat or
  a cut-out of its own on it.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on, or on after it goes off - is carried across **from Sonoff's firmware to
Tasmota**, and the end of the run says so. It is not carried across to ESPHome:
set it there yourself, with `Relay inching`.
[What happens to your device](../../docs/what-happens.md#inching) says how to set
and change it, and what the run says of a time it cannot carry.

Two things are this device's own:

- **The dry contact goes on following the main relay** when it switches itself.
- **If auto mode was on**, a relay set to come on by itself is not carried across,
  and the end of the run says so: auto mode stops with Sonoff's firmware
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

# Sonoff POW Elite 20A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-pow-elite-20a.json)](README.md)

## Where it stops

The tool turns a conversion of it down, and offers to read it out in full
([`docs/readouts.md`](../../docs/readouts.md)).

**In the emulator:** a readout of its test copy comes out whole: all seven
stages complete, the flash read matching the device's own hash, and the
website's own code taking it as a POWR320D on 1.2.0, under the firmware name
`FWSW-E32POWP-POWPRO-ESP32D0WDV3`. The device is then back on Sonoff's
firmware, starting from its `ota_0` slot and registering at the cloud stub
again as 1.2.0, and again after a power cycle. A conversion is turned down
with nothing written, and the stub serves no update: the run stops at the
account's question, which lists the device as not supported. Were its status
`testers-wanted`, the tool would convert it, so it is the status that holds
the conversion back. Told to convert it all the same, as the emulator's check
of it does, the tool takes it to Tasmota and to ESPHome, and from each to the
other; on both its button and the network switch the relay, whose coils are
pulsed as they should be, and the meter reads the load behind it on and off
(24 December 2026).

It runs the same Sonoff firmware as the [POW Elite 16A](../sonoff-pow-elite/README.md),
which the tool converts. So its test copy in the emulator is the 16A's: the
public dump of a POWR316D with eWeLink's 1.2.0 update for both, under a
made-up identity, found as a POWR320D by its eWeLink product model and run on
a POWR320D's board, GPIO21 held low and GPIO23 left high, so that Sonoff's
firmware drives the latching relay ([why](#which-relay-sonoffs-firmware-drives)).
Such a copy shows the firmware and the tool's path, not the device: no real
one's partition table, bootloader or factory data has been read. A readout of
a real one would show them, and whether its GPIO21 reads low and its GPIO23
high.

## The device

Sonoff's DIN-rail power meter and switch with a small display, the
**POWR320D**, rated 20 A. Its stock model, below, is also the 16 A POWR316D's
and the [POWR316's](../sonoff-powr316/README.md), whose relay is a plain one
on GPIO13: the tool takes a device for this one only where eWeLink calls it
a POWR320D.

| | |
|---|---|
| Chip | ESP32 |
| Firmware name | `FWSW-E32POWP-POWPRO-ESP32D0WDV3` |
| Flash | not known: no real one has been read |
| Stock model | `SN-ESP32D0-POWR3-01` |
| Relay | latching: a pulse on GPIO2 turns it on, on GPIO4 off |
| Status LED | GPIO18, inverted |
| Wi-Fi LED | GPIO5, inverted |
| Power meter | CSE7766 on UART, RX GPIO16, 4800 baud, even parity |
| Display | TM1621: CS GPIO25, data GPIO14, read GPIO26, write GPIO27 |
| Button | GPIO0, active low |

Pins from [ESPHome's page](https://devices.esphome.io/devices/sonoff-pow-elite-20a/)
and [Blakadder's template](https://templates.blakadder.com/sonoff_POWR320D.html),
which agree: the template has the relay's pair as Tasmota's `Relay_b1` on
GPIO4 and `Relay_b2` on GPIO2, and Tasmota pulses the higher for on.

### Which relay Sonoff's firmware drives

Its firmware reads GPIO21 and GPIO23 at start-up to know which board it runs
on, and on a POWR320D's, GPIO21 low and GPIO23 high, pulses GPIO2 for on and
GPIO4 for off, as its published pins say, with limits of 21 A and 5000 W ([the
POW Elite 16A's
page](../sonoff-pow-elite/README.md#which-relay-sonoffs-firmware-drives), which
has the three boards it knows). In 1.2.0, the version its test copy runs, the
pulse lasts 75 FreeRTOS ticks (`vTaskDelay(75)`), then both pins go low. A tick
is a millisecond: in the emulator, its pins read a hundred times a second and
its button pressed ten times (24 December 2026), 1.2.0 pulsed GPIO2 each time
for on, and GPIO4 for off and at start-up, for 66 to 80 ms, never both
together, and never raised GPIO13. This project's ESPHome pulses for 75 ms too,
and Tasmota for 40 unless you set `SetOption45`. With GPIO21 high the firmware
takes a third board, whose relay it drives the same way, with higher limits: so
the emulator, which shows the relay and not the limits, cannot tell the two
apart.

## Inching

Inching set in the eWeLink app - the relay switches itself off a set time after it
comes on, or on after it goes off - is carried across **from Sonoff's firmware to
Tasmota**, and the end of the run says so. It is not carried across to ESPHome:
set it there yourself, with `Relay inching`.
[What happens to your device](../../docs/what-happens.md#inching) says how to set
and change it, and what the run says of a time it cannot carry.

## Files

- **Tasmota**: the official release, unchanged, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py).
- **ESPHome**: [`esphome.yaml`](esphome.yaml); [`esphome.md`](esphome.md) says
  what it reports.
- **Flash layout**: expected to be the POW Elite 16A's, the S60's table; a
  device laid out otherwise stops the run before anything is written.
- **Calibration**: not carried over, as on the POW Elite 16A.
- **Back to Sonoff**: the tool writes back the device's own backup, taken before
  anything of Sonoff's is written over; without it, Sonoff's official firmware for
  it, with the identity the device keeps or your eWeLink account holds
  ([how](../../docs/what-happens.md#changing-firmware-later)).
- **How it is converted**: not yet ([where it stops](#where-it-stops)). The route
  is the S60's ([`docs/what-happens.md`](../../docs/what-happens.md)), with the
  firmware for its chip. [`docs/adding-a-device.md`](../../docs/adding-a-device.md)
  says how a device is added.

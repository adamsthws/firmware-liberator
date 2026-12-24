# Sonoff POWR316

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-powr316.json)](README.md)

## Where it stops

The tool turns a conversion of it down, and offers to read it out in full
([`docs/readouts.md`](../../docs/readouts.md)).

**In the emulator:** a readout of its test copy comes out whole: all seven
stages complete, the flash read matching the device's own hash, and the
website's own code taking it as a POWR316 on 1.2.0, under the firmware name
`FWSW-E32POWP-POWPRO-ESP32D0WDV3`. The device is then back on Sonoff's
firmware, starting from its `ota_0` slot and registering at the cloud stub
again as 1.2.0, and again after a power cycle. A conversion is turned down
with nothing written, and the stub serves no update: the run stops at the
account's question, which lists the device as not supported. Were its status
`testers-wanted`, the tool would convert it to Tasmota, its relay and meter
checked (230 V and 100 W with the relay on), so it is the status that holds
the conversion back. Switched through the cloud stub, Sonoff's firmware there
raised GPIO13 for on and lowered it for off, and reported 230.08 V and
99.99 W with the relay on.

It has the [POW Elite 16A](../sonoff-pow-elite/README.md)'s stock model,
which the tool converts, and is taken to run the same Sonoff firmware. So its
test copy in the emulator is the 16A's: the public dump of a POWR316D with
eWeLink's 1.2.0 update for it, under a made-up identity, found as a POWR316
by its eWeLink product model and run on a POWR316D's board, GPIO21 and GPIO23
held low ([why](#which-relay-sonoffs-firmware-drives)). Such a copy shows the
firmware and the tool's path, not the device: no real one's partition table,
bootloader, factory data or firmware has been read. A readout of a real one
would show them.

Its firmware's name, below, is the POW Elite's, assumed, not seen: accounts
have shown its stock model, never a version, and no update for a POWR316 is
published. Where the update eWeLink offers the device names another firmware,
a readout stops at its first stage, nothing written, with the name logged and
the offer sent with the first stage. Where nothing names its firmware, the
reading program is sent under the assumed name, and if the device's firmware
has another, Sonoff's updater refuses the file and the device stays on
Sonoff's firmware
([why](../../docs/adding-a-device.md#learning-the-firmware-name)).

## The device

Sonoff's DIN-rail power meter and switch without a display, the
**POWR316** (POW Origin), rated 16 A. Its stock model, below, is also the
POW Elite 16A's (POWR316D) and 20A's (POWR320D): the tool takes a device for
this one only where eWeLink calls it a POWR316.

| | |
|---|---|
| Chip | ESP32 |
| Firmware name | `FWSW-E32POWP-POWPRO-ESP32D0WDV3` |
| Flash | not known: no real one has been read |
| Stock model | `SN-ESP32D0-POWR3-01` |
| Relay | GPIO13 |
| Status LED | GPIO18, inverted |
| Wi-Fi LED | GPIO5, inverted |
| Power meter | CSE7766 on UART, RX GPIO16, 4800 baud, even parity |
| Button | GPIO0, active low |

Pins from [ESPHome's page](https://devices.esphome.io/devices/sonoff-powr316-16a/)
and [Blakadder's template](https://templates.blakadder.com/sonoff_POWR316.html),
which agree: the POWR316D's, without its display's four pins.

### Which relay Sonoff's firmware drives

The POW Elite's firmware 1.2.0 knows three boards by GPIO21 and GPIO23 at
start-up ([how](../sonoff-pow-elite/README.md#which-relay-sonoffs-firmware-drives)),
and nothing else: no setting or factory field, and no board without the
display. A POWR316 on that firmware can only be its POWR316D's board, both
pins low, which drives GPIO13, as its published pins say. The firmware then
drives the display's pins with nothing on them, and cannot tell a POWR316 from
a POWR316D; only eWeLink's product model does.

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

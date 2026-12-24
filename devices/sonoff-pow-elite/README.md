# Sonoff POW Elite 16A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-pow-elite.json)](README.md)

## Testing

**In the emulator:** it converts, from a public dump of a stock one, to Tasmota
and to ESPHome and back to Sonoff's firmware. The emulator has none of its
hardware but its CSE7766 meter, which Tasmota and ESPHome both read, so the rest
of its wiring below is what its sources say, not what was seen. Sonoff's
firmware 1.0.0 reads the meter too (230.08 V and 99.99 W with the relay on,
through eWeLink), as the emulated board holds GPIO23 low, the pin by which that
firmware knows a 316D ([below](#which-relay-sonoffs-firmware-drives)): seen
with GPIO21 left high, and again with it held low too, as the board holds it
now. Its
stock 1.2.0, eWeLink's update for it on the same flash (`public_dump.py
sonoff-pow-elite --copy 1.2.0`), converts to Tasmota and back to Sonoff's
firmware, and to ESPHome, every check passed; back on Sonoff's firmware it
reads the meter as 1.0.0 does, now that the board holds GPIO21 low too.

**A real one's readout** (stock 1.2.0, release 3.3.0) agreed with all of it: an
ESP32 revision 3.0 with no PSRAM and 4 MB of flash, the S60's partition
table and the public dump's bootloader byte for byte, and as its app eWeLink's
1.2.0 update, byte for byte. Its GPIO21 and GPIO23 read low, as a 316D's must.

**Worth checking:** whether the relay, display, button and LEDs work, and what
the meter reads against a load you know.

**What real ones have reported so far** (to release 3.3.0, from the
[reports runs send](../../docs/what-the-tool-sends.md)): two runs to Tasmota on
POWR316D on stock 1.2.0, on the same day and the same kind of computer, none
converted. A readout of one was sent in whole ([above](#testing)).

- One stopped for a weak signal (-73 dBm) at committing the new layout (E3),
  nothing written: with 4.0.0 a run goes on at that signal.
- One, at -82 dBm, committed the new layout (E3) and uploaded official Tasmota
  to its safeboot (F2), then never came back after its settings were reset
  (F4), neither on your Wi-Fi nor on its own network: switch it off and on and
  start the tool again, which carries the run on. Its 1.2.0 passes that step in
  the emulator, so its signal is the likely cause.

## The device

Sonoff's DIN-rail power meter and switch with a small display, the **POWR316D**.
Its stock model, below, is also the [20 A POWR320D's](../sonoff-pow-elite-20a/README.md),
whose relay is a latching one on other pins, and the [POWR316's](../sonoff-powr316/README.md),
which has no display: the tool converts a device eWeLink calls a POWR316D,
and no other.

| | |
|---|---|
| Chip | ESP32 |
| Firmware name | `FWSW-E32POWP-POWPRO-ESP32D0WDV3` |
| Flash | 4 MB |
| Stock model | `SN-ESP32D0-POWR3-01` |
| Relay | GPIO13 |
| Status LED | GPIO18, inverted |
| Wi-Fi LED | GPIO5, inverted |
| Power meter | CSE7766 on UART, RX GPIO16, 4800 baud, even parity |
| Display | TM1621: CS GPIO25, data GPIO14, read GPIO26, write GPIO27 |
| Button | GPIO0, active low |

Pins from [ESPHome's page](https://devices.esphome.io/devices/sonoff-pow-elite-16a/)
and [Blakadder's template](https://templates.blakadder.com/sonoff_POWR316D.html),
which agree.

### Which relay Sonoff's firmware drives

Sonoff's firmware is the same for both models. It tells them apart by the
board, not by its settings or factory data, which say POWR316D on either. At
start-up 1.2.0 reads GPIO21 and GPIO23, each an input with its pull-up on,
once, and keeps what it found as one of three boards:

| GPIO21 | GPIO23 | Board | Relay | Current and power limits |
|---|---|---|---|---|
| Low | Low | POWR316D | GPIO13, high for on | 17 A, 4000 W |
| Low | High | POWR320D | latching: a pulse on GPIO2 for on, on GPIO4 for off, then both low | 21 A, 5000 W |
| High | either | none listed | latching, the same pair | 26 A, 6250 W |

GPIO18's LED follows the relay either way. Nothing else decides it: what
was found is read by the relay's switch and the two tables of limits alone.
So a 316D's board must hold both pins low, and a 320D's GPIO21 low and GPIO23
to its pull-up. The third board, whose limits suggest a device of about
25 A, matches none listed here.

1.2.0's table above was read in its code: where it starts, the relay's
switch, and the two tables of limits. 1.0.0's code was read before it, for
GPIO23: the function that reads it, and the relay's switch, which branches
on what it found. A real 316D's readout read GPIO21 and GPIO23 low, as a
316D's must.

In the emulator, which idles every input high, 1.0.0 pulsed GPIO2 and GPIO4
and never raised GPIO13 until the board held GPIO23 low; GPIO21, left high,
made no difference to it. The emulated load
never came on, and the firmware took none of the meter's frames that said
there was no load, voltage and all: it reported 0 V and 0 W. 1.2.0 with only
GPIO23 held low took the third board: switched on through the cloud stub, it
pulsed GPIO2, never raised GPIO13, and reported 230.08 V and 0 W. The relay
check of a run back to Sonoff's firmware still passed it, as the voltage fell
to 0 V with the relay off. The emulated board now holds both low (`HELD_LOW`
in `tools/espressif/emulator/board.py`), and 1.2.0 raises GPIO13 for on and
lowers it for off, and reports 230.08 V and 99.99 W with the relay on, as
the board's outputs, read through QEMU's monitor, and the readings through
eWeLink showed.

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
- **Flash layout**: Sonoff's, the same table as the S60's
  ([`artifacts/sonoff-s60-partition-table.bin`](../../artifacts/README.md)).
- **Calibration**: not carried over. Its factory values are in the stock settings
  as the S60's are, but how its firmware applies them has not been read, so a
  converted one measures as Tasmota or ESPHome does uncalibrated.
- **Back to Sonoff**: the tool writes back the device's own backup, taken before
  anything of Sonoff's is written over; without it, Sonoff's official firmware for
  it, with the identity the device keeps or your eWeLink account holds
  ([how](../../docs/what-happens.md#changing-firmware-later)).
- **How it is converted**: as the S60 is ([`docs/what-happens.md`](../../docs/what-happens.md)),
  with the firmware for its chip. [`docs/adding-a-device.md`](../../docs/adding-a-device.md)
  says how a device is added.

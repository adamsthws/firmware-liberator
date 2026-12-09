# Sonoff TH Elite 20A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-th-elite.json)](README.md)

## Testing

**In the emulator:** it converts, from a public dump of a stock one, to Tasmota
and to ESPHome and back to Sonoff's firmware. The emulator has none of its
hardware, so its wiring below is what its sources say, not what was seen.

**Worth checking:** whether the relay, display, sensor, button and LEDs work,
and whether a run leaving Tasmota came through its temporary layout table.

## The device

Sonoff's thermostat switch with a socket for a sensor and a display, the
**THR320D**. Its stock model, below, is also the [THR316D's](../sonoff-th-elite-16a/README.md),
which is wired otherwise: the tool converts a device eWeLink calls a THR320D,
and no other.

| | |
|---|---|
| Chip | ESP32 |
| Firmware name | `FWSW-E32THR3-THR3-ESP32D0WDV3` |
| Flash | 4 MB |
| Stock model | `SN-ESP32D0-THR3-01` |
| Main relay | latching: a pulse on GPIO22 turns it on, on GPIO19 off. **Both on together overheats the device** |
| Dry contact | GPIO4 |
| LEDs | GPIO16, GPIO15, GPIO13, inverted |
| Display | TM1621: CS GPIO17, data GPIO5, read GPIO23, write GPIO18 |
| Sensor socket | data GPIO25, power GPIO27 |
| Button | GPIO0, active low |

Pins from [ESPHome's page](https://devices.esphome.io/devices/sonoff-thr320d/)
and [Blakadder's template](https://templates.blakadder.com/sonoff_THR320D.html),
which agree but for the main relay's two pins: ESPHome's page has GPIO19 turn
it on, while the template, as Tasmota reads a latching pair (`Relay_b2`, the
higher, for on), has GPIO22. Sonoff's own firmware pulses GPIO22 for on
([below](#which-relay-sonoffs-firmware-drives)), so the template is right, and
this project's ESPHome follows it.

### Which relay Sonoff's firmware drives

Sonoff's firmware is the same for the THR320D and the
[THR316D](../sonoff-th-elite-16a/README.md), and drives both models' relays
on every switch, with no pin read to tell them apart:

- **On**: GPIO21 high, the THR316D's relay; GPIO22 high, then low again a
  moment later, the THR320D's latching relay; GPIO4 high; GPIO16, the relay's
  LED, low.
- **Off**: GPIO21 low; GPIO19 high, then low again; GPIO4 low; GPIO16 high.

The pulse ends on a one-shot timer, `timerFor20ASw`: of 30 FreeRTOS ticks in
1.0.2, 75 in 1.3.0. At start-up the firmware does the same from the state it
kept. Each board has
only its own relay fitted, so the other's pins drive nothing. GPIO4, the dry
contact here, follows the main relay in Sonoff's firmware; this project's
Tasmota and ESPHome switch it on its own, as their sources do.

This was read in the code of the public dump's 1.0.2 and of eWeLink's 1.3.0
update (`public_copies.py`'s file): the relay's switch, which sets each pin
through the same two functions (`gpio_set_level` with 1 or 0), and the
timer's callback, which lowers GPIO22 after on and GPIO19 after off. The one
`gpio_config` at start-up sets GPIO4, 13, 16, 19, 21, 22 and 27 as outputs.
The switch branches on nothing but the state asked for: no input pin chooses
a model, as GPIO21 and GPIO23 do in the POW Elite's firmware
([its page](../sonoff-pow-elite/README.md#which-relay-sonoffs-firmware-drives)).
1.2.0 is not published, and was not read.

A real unit agrees: an owner found GPIO22 pulses its relay on and GPIO19 off
([devices.esphome.io #1462](https://github.com/esphome/devices.esphome.io/pull/1462),
for a unit they call a THR320). ESPHome's device page for the THR320D had the
two the other way round since March 2024, when the relays' `inverted` setting
was taken out without swapping the pins; this project's ESPHome config had
followed it until 2026.10.0-5. The page's fix was sent upstream
([Fixes sent upstream](../../docs/upstream-contributions.md#the-th-elite-20as-main-relay)).

## Files

- **Tasmota**: the official release, unchanged, given the template in
  [`tools/autoflash/kinds.py`](../../tools/autoflash/kinds.py).
- **ESPHome**: [`esphome.yaml`](esphome.yaml); [`esphome.md`](esphome.md) says
  what it reports.
- **Flash layout**: its own
  ([`artifacts/sonoff-th-elite-partition-table.bin`](../../artifacts/README.md)),
  with smaller app slots, so it runs a smaller Tasmota part way through. Its
  first app slot leaves no room in front of Tasmota for the small firmware that
  moves a device off it. So a TH Elite leaving Tasmota, for ESPHome or for
  Sonoff's firmware, spends a short time on a temporary layout table, and always
  goes through the full Tasmota that writes its own table back. A power cut then
  does no harm: run the tool again and it carries on.
- **Calibration**: none, as it has no meter.
- **Back to Sonoff**: the tool writes back the device's own backup, taken before
  anything of Sonoff's is written over; without it, Sonoff's official firmware for
  it, with the identity the device keeps or your eWeLink account holds
  ([how](../../docs/what-happens.md#changing-firmware-later)).
- **How it is converted**: as the S60 is ([`docs/what-happens.md`](../../docs/what-happens.md)),
  with the firmware for its chip. [`docs/adding-a-device.md`](../../docs/adding-a-device.md)
  says how a device is added.

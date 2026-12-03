# Sonoff POWR316

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-powr316.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A 16 A switch with a power meter.

| | |
|---|---|
| Chip | ESP32 |
| Stock model | `SN-ESP32D0-POWR3-01` |
| Product models | `POWR316` |

ESPHome's page for the POWR316 lists an ESP32 and a CSE7766 meter chip. It reports the same firmware model as the [POW Elite 16A](../sonoff-pow-elite/README.md) (POWR316D), which the tool tells apart by product model.

## For a readout

- **Closest route**: The Espressif route, as the [Sonoff MINI Extreme](../sonoff-minir4/README.md) uses it on an ESP32.
- **Same firmware model as**: [Sonoff POW Elite 20A](../sonoff-pow-elite-20a/README.md), [Sonoff POW Elite 16A](../sonoff-pow-elite/README.md).
- **Not known**: whether it has a display, as the POWR316D has.
- **Sources**: [ESPHome's page for the POWR316](https://devices.esphome.io/devices/sonoff-powr316-16a/).

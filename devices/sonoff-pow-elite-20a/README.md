# Sonoff POW Elite 20A

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-pow-elite-20a.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A power meter and switch with a display, rated 20 A.

| | |
|---|---|
| Chip | ESP32 |
| Stock model | `SN-ESP32D0-POWR3-01` |
| Product models | `POWR320D` |

It reports the same firmware model as the [POW Elite 16A](../sonoff-pow-elite/README.md) (POWR316D), which the tool tells apart by product model; the two are wired differently ([`kinds.py`](../../tools/autoflash/kinds.py)).

## For a readout

- **Closest route**: The Espressif route, as the [Sonoff MINI Extreme](../sonoff-minir4/README.md) uses it on an ESP32.
- **Same firmware model as**: [Sonoff POWR316](../sonoff-powr316/README.md), [Sonoff POW Elite 16A](../sonoff-pow-elite/README.md).
- **Sources**: [ESPHome's page for the POW Elite 20A](https://devices.esphome.io/devices/sonoff-pow-elite-20a/)

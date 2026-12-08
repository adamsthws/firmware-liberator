# Sonoff MINI Extreme Matter

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-minir4m.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). It is locked: reported so (secure boot and flash encryption), and its own update file, 1.2.0, is signed for secure boot, so it takes only Sonoff's signed images and this tool's route cannot work ([how that shows](../../docs/espressif-research.md#locked-devices)).

## The device

The Matter version of the MINI Extreme.

| | |
|---|---|
| Chip | ESP32-C3 |
| Stock model | `SN-ESP32C3-MINIR4M` |
| Product models | `MINIR4M` |

Readouts sent in show an ESP32-C3's firmware model. A forum thread reports its flash locked, with secure boot and flash encryption; ESPHome's page for it says no reflash is possible.

## For a readout

- **Closest route**: The Espressif route, as the [Sonoff BASICR4](../sonoff-basicr4/README.md) uses it on an ESP32-C3. It is not expected to work: a locked flash is not one this tool's route can read or write.
- **Not known**: whether any other route in exists.
- **Sources**: [a forum thread on the MINIR4M's locked flash](https://www.elektroda.com/news/news4160452.html); [ESPHome's page for the MINIR4M](https://devices.esphome.io/devices/sonoff-minir4m/).

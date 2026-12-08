# Sonoff MINI-2GS

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-mini-2gs.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)). It is locked: its update file, 1.1.2, is signed for secure boot, so it takes only Sonoff's signed images and this tool's route cannot work ([how that shows](../../docs/espressif-research.md#locked-devices)).

## The device

A 2-channel Wi-Fi switch with Matter, sold as the MINI DUO.

| | |
|---|---|
| Chip | ESP32-C3 |
| Stock model | `SN-ESP32C3X-MINI2GS-01` |
| Product models | `MINI-2GS` |

Its update file (`FWSW-E322GS-SWITCHES-ESP32C3X`, 1.1.2, published in FlashDumps) is an ESP32-C3 image, with Matter and secure boot built in. A Matter device has been locked before ([locked devices](../../docs/espressif-research.md#locked-devices)).

## For a readout

- **Closest route**: The Espressif route, as the [Sonoff BASICR4](../sonoff-basicr4/README.md) uses it on an ESP32-C3. It cannot work: a signed image is all it takes.
- **Not known**: what `C3X` in its firmware model means.
- **Sources**: [a retailer's page for the MINI-2GS](https://openelab.io/nl/products/mini-2gs); [its update file in FlashDumps](https://github.com/openshwprojects/FlashDumps/tree/main/IoT/zOTAz/eWeLink).

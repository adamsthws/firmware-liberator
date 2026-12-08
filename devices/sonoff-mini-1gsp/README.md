# Sonoff MINI ONE PM

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-mini-1gsp.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A one-channel Wi-Fi switch with Matter and a power meter, sold as the MINI ONE PM.

| | |
|---|---|
| Chip | ESP32-C6 |
| Stock model | `SN-ESP32C6-MINI1GSP-01` |
| Product models | `MINI-1GSP`, `MINI-1GSP-TEST` |

Sonoff sells it as the MINI-1GSP, and its page gives a load of up to 16 A and metering in both directions. Its chip is read from names: its firmware model and the name of its update file both say ESP32-C6. The one readout sent in showed the product model `MINI-1GSP-TEST` with this firmware model, not `MINI-1GSP`, so the page lists both.

The update eWeLink offered it, 1.0.7, is a FOTA container named `SN-ESP32C6-MINI1GSP-01` whose payload is not a plain ESP image: it is encrypted or compressed ([the Espressif research](../../docs/espressif-research.md#locked-devices)).

## For a readout

- **Closest route**: None yet: the Espressif route has no ESP32-C6 support.
- **Not known**: whether its update is encrypted or only compressed, and whether its flash is locked.
- **Sources**: [Sonoff's page for the MINI ONE PM](https://sonoff.tech/products/sonoff-mini-one-pm-matter-over-wifi-smart-switch-mini-1gsp) (read in a headless browser: the 16 A load and the metering both ways); the firmware model a readout showed, and its update file as eWeLink offered it ([measured](../../docs/espressif-research.md#locked-devices)).

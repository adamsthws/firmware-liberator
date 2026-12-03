# Sonoff RF Bridge 433

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-rfbridge433.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A bridge between Wi-Fi and 433 MHz radio remotes and sensors.

| | |
|---|---|
| Chip | ESP8285 |
| Stock model | `PSF-BRA-GL` |
| Product models | `RFBRIDGE433` |

A wiki of a Tasmota fork says the bridge has two separate chips, an ESP8285 for Wi-Fi and an EFM8BB1 for radio. A conversion would have to leave the radio chip as it is.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it.
- **Sources**: [a Tasmota fork's wiki page on the RF Bridge 433](https://github.com/stodev-com-br/Tasmota/wiki/Sonoff-RF-Bridge-433).

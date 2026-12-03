# Sonoff S26

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-s26.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A Wi-Fi smart socket.

| | |
|---|---|
| Chip | ESP8266 |
| Stock model | `PSA-B01-GL` |
| Product models | `S26`, `S26R1` |

The firmware model is the S20's, and readouts sent in show the original S26 and the S26R1 with it ([the Espressif research](../../docs/espressif-research.md#learning-the-firmware-name)); the S26R2 reports another, PSF-B01-GL, and has [its own page](../sonoff-s26r2/README.md). S26 and S26R1 are one page because both report the same firmware model and no source seen tells them apart; it is not known whether they are one device.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it.
- **Same firmware model as**: [Sonoff SV](../sonoff-sv/README.md), [Sonoff S20](../sonoff-s20/README.md).
- **Not known**: whether the S26 and S26R1 differ in hardware; which of them reports which firmware version.
- **Sources**: [Tasmota's page for the S26](https://tasmota.github.io/docs/devices/Sonoff-S26-Smart-Socket).

# Sonoff SV

## Status

[![Status](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fadamsthws%2Ffirmware-liberator%2Fmain%2Fdevices%2Fstatus%2Fsonoff-sv.json)](README.md)

## Where it stops

Not worked on yet ([what that means for a listed device](../README.md#devices-listed-without-a-kind)).

## The device

A switch that Tasmota's page describes as almost the same as the Basic R1, with DC power and more pins.

| | |
|---|---|
| Chip | ESP8266 |
| Stock model | `PSA-B01-GL` |
| Product models | `SV` |

Tasmota's page names no chip. It reports the S20's firmware model, as do readouts sent in for the original S26 and the S26R1 ([the Espressif research](../../docs/espressif-research.md#learning-the-firmware-name)), so its chip is taken to be the S20's, an ESP8266.

## For a readout

- **Closest route**: The ESP8266 route, as the [Sonoff S20](../sonoff-s20/README.md) uses it.
- **Same firmware model as**: [Sonoff S26](../sonoff-s26/README.md), [Sonoff S20](../sonoff-s20/README.md).
- **Not known**: whether its chip is the S20's, beyond sharing its firmware model.
- **Sources**: [Tasmota's page for the SV](https://tasmota.github.io/docs/devices/Sonoff-SV/).
